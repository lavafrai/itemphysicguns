import base64
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

from catalog import CONFIG, curseforge_files, make_plan, read_json, targets, write_json
from compat import build_matrix
from compat import test_matrix as smoke_jobs
from dependencies import DependencyError, inspect, range_matches, resolve
from portable import MAVEN_CENTRAL, MAVEN_MIRROR, compile_libraries, download
from report import collect, render, status_for
from runner import addon_content_hash, execute, install_profile, run, starter_weapon_arguments


def release(identifier, mod, channel="release", requires=()):
    return {"id": identifier, "project": mod, "mod": mod, "games": ["1.20.1"],
            "loaders": ["forge"], "channel": channel, "date": identifier, "requires": requires}


class CompatibilityTest(unittest.TestCase):
    def test_portable_download_waits_and_recovers_from_429_and_404(self):
        url = "https://example.test/library.jar"
        responses = [HTTPError(url, 429, "Too Many Requests", {"Retry-After": "15"}, None),
                     HTTPError(url, 404, "Not Found", {}, None), io.BytesIO(b"downloaded")]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "library.jar"
            with (patch("portable.urlopen", side_effect=responses) as fetch,
                  patch("portable.time.sleep") as wait,
                  patch("portable.uniform", return_value=0.5),
                  patch("builtins.print") as log):
                self.assertEqual(download(url, path), path)
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual([call.args[0] for call in wait.call_args_list], [15, 8.5])
            self.assertEqual(path.read_bytes(), b"downloaded")
            self.assertIn(url, log.call_args.args[0])

    def test_portable_download_stops_and_names_the_url_after_permanent_failure(self):
        url = "https://example.test/library.jar"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "library.jar"
            for code, count in [(404, 5), (403, 1)]:
                with (self.subTest(code=code),
                      patch("portable.urlopen", side_effect=HTTPError(url, code, "Unavailable", {}, None)) as fetch,
                      patch("portable.time.sleep"),
                      patch("builtins.print")):
                    with self.assertRaises(OSError) as raised:
                        download(url, path)
                    self.assertIn(url, str(raised.exception))
                    self.assertIn(str(code), str(raised.exception))
                    self.assertEqual(fetch.call_count, count)
                    self.assertFalse(path.exists())

    def test_share_compile_library_from_mirror_and_verify_it_without_downloading(self):
        source = MAVEN_CENTRAL + "example/library.jar"
        mirror = MAVEN_MIRROR + "example/library.jar"
        payload = b"library"
        expected = hashlib.sha256(payload).hexdigest()
        with (tempfile.TemporaryDirectory() as directory,
              patch("portable.ARTIFACTS", {"library.jar": (source, expected)})):
            root = Path(directory)
            jar = root / "library.jar"
            responses = [HTTPError(mirror, 403, "Unavailable", {}, None), io.BytesIO(payload)]
            with patch("portable.urlopen", side_effect=responses) as fetch, patch("builtins.print"):
                self.assertEqual(compile_libraries(root), [jar])
                self.assertEqual([call.args[0].full_url for call in fetch.call_args_list], [mirror, source])
            with patch("portable.urlopen") as fetch:
                self.assertEqual(compile_libraries(root, allow_download=False), [jar])
                jar.write_bytes(b"corrupted")
                with self.assertRaisesRegex(ValueError, "Missing or invalid compile library"):
                    compile_libraries(root, allow_download=False)
                fetch.assert_not_called()

    def test_manifest_resolution_adds_geckolib_and_accepts_embedded_modules(self):
        def artifact(mod, version, **metadata):
            jar = io.BytesIO()
            with ZipFile(jar, "w") as archive:
                archive.writestr("fabric.mod.json", json.dumps({"id": mod, "version": version} | metadata))
            return jar.getvalue()

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pointblank = root / "pointblank.jar"
            with ZipFile(pointblank, "w") as jar:
                jar.writestr("fabric.mod.json", json.dumps({
                    "id": "pointblank", "version": "1.11.1",
                    "depends": {"geckolib": [">=4.5.8 <5", "=5.1"], "embedded": "*"},
                    "jars": [{"file": "META-INF/jars/embedded.jar"}],
                }))
                jar.writestr("META-INF/jars/embedded.jar", artifact("embedded", "1.0"))
            for name, version in (("bad", "4.5.7"), ("good", "4.5.8")):
                (root / f"{name}.jar").write_bytes(artifact("geckolib", version))
            (root / "unavailable.jar").write_bytes(artifact("geckolib", "4.5.8", depends={"missing-library": "*"}))
            catalog = {"geckolib": [{"id": name, "version": "4.5.8"} for name in ("bad", "unavailable", "good")]}

            def fetch(row):
                return root / f"{row['id']}.jar"

            selected = {}
            self.assertEqual(resolve([pointblank], selected, catalog, "fabric", fetch)["geckolib"]["id"], "good")
            self.assertEqual(selected, {"geckolib": root / "good.jar"})
            with self.assertRaisesRegex(DependencyError, "pointblank.*geckolib"):
                resolve([pointblank], {}, {}, "fabric", fetch)

    def test_forge_manifests_respect_client_requirements_and_maven_ranges(self):
        with tempfile.TemporaryDirectory() as directory:
            jar = Path(directory) / "test.jar"
            meta = """
[[mods]]
modId = "pointblank"
version = "${file.jarVersion}"
[[dependencies.pointblank]]
modId = "geckolib"
mandatory = true
side = "CLIENT"
versionRange = "[4.5.8,5)"
[[dependencies.pointblank]]
modId = "server_only"
type = "required"
side = "SERVER"
[[dependencies.pointblank]]
modId = "optional_mod"
type = "optional"
"""
            with ZipFile(jar, "w") as archive:
                archive.writestr("META-INF/MANIFEST.MF", "Implementation-Version: 1.11.1\r\n")
                archive.writestr("META-INF/mods.toml", meta)
                archive.writestr("META-INF/neoforge.mods.toml", meta)
            for loader in ("forge", "neoforge"):
                provided, required, _ = inspect(jar, loader)
                self.assertEqual(provided["pointblank"], {"1.11.1"})
                req, = required
                self.assertEqual(req.mod, "geckolib")
                self.assertTrue(range_matches("4.5.8", req.ranges[0], loader))
                self.assertFalse(range_matches("5", req.ranges[0], loader))
                self.assertTrue(range_matches("5.1", "(,4.0],[5.1,)", loader))

    def test_public_curseforge_lists_and_downloads_files_without_an_api_key(self):
        release_info = {"fileName": "itemphysic-1.8.9-mc1.20.1.jar", "displayName": "1.8.9",
                        "gameVersions": ["1.20.1", "Forge"], "releaseType": 1,
                        "dateCreated": "2025-01-01T00:00:00Z"}
        pages = [
            {"data": [release_info | {"id": 100}], "pagination": {"pageSize": 1, "totalCount": 2}},
            {"data": [release_info | {"id": 101}], "pagination": {"pageSize": 1, "totalCount": 2}},
        ]
        with patch("catalog.get_json", side_effect=pages) as fetch:
            releases = list(curseforge_files(258587, None, ["1.20.1"]))
        self.assertIn("pageIndex=1", fetch.call_args.args[0])
        self.assertEqual([row["id"] for row in releases], ["cf:100", "cf:101"])
        self.assertEqual(releases[0]["url"], "https://www.curseforge.com/api/v1/mods/258587/files/100/download")

    def test_every_target_has_a_build_recipe_and_a_pinned_loader(self):
        recipes = list(targets(read_json(CONFIG)))
        self.assertEqual(len(recipes), 40)
        self.assertEqual(sum(bool(target["build"].get("portable")) for target in recipes), 38)
        self.assertTrue(all(target["build"]["loader_version"] for target in recipes))

    def test_planner_includes_each_public_release_and_exact_dependency(self):
        config = read_json(CONFIG)
        files = [
            release("physics-full", "itemphysic", requires=[("creativecore", "core-old")]),
            release("physics-lite", "itemphysiclite"),
            release("weapon-new", "tacz"), release("weapon-old", "tacz", "alpha"),
            release("core-recent", "creativecore"),
            release("core-old", "creativecore") | {"games": ["1.20"]},
        ]
        plan = make_plan(config, files, {})
        self.assertEqual(len(plan["targets"]), 40)
        self.assertEqual(len(plan["minecraft"]), 23)
        cases = plan["cases"]
        self.assertEqual({key for case in cases for key in case["covers"]},
                         {"physics-full", "physics-lite", "weapon-new", "weapon-old"})
        self.assertEqual(len(cases), 4)
        for case in cases:
            if case["physics"] == "physics-full":
                self.assertEqual(case["dependencies"], ["core-old"])
        self.assertEqual(len(smoke_jobs(plan, "", 1)["include"]), 4)
        self.assertEqual(smoke_jobs(plan, "26.3-fabric", 1)["include"], [])

    def test_compatibility_tests_require_physics_on_exact_game_and_loader(self):
        config = read_json(CONFIG)
        releases = [
            release("weapon", "gunsplusplus") | {
                "games": ["1.21.1", "1.21.2"], "loaders": ["fabric", "neoforge"]},
            release("physics", "itemphysiclite") | {"games": ["1.21.1"], "loaders": ["fabric"]},
        ]
        plan = make_plan(config, releases, {})
        self.assertEqual(plan["test_targets"], ["1.21.1-fabric"])
        case, = plan["cases"]
        self.assertEqual((case["target"], case["physics"], case["weapon"]),
                         ("1.21.1-fabric", "physics", "weapon"))
        self.assertEqual(smoke_jobs(plan, "1.21.2-fabric", 1)["include"], [])
        self.assertEqual(len(build_matrix(plan, "")["include"]), 40)

    def test_report_requires_execution_and_matching_visual_approval(self):
        self.assertEqual(status_for([], [], {}, set(), False, True)[0], "absent")
        self.assertEqual(status_for([], [], {}, set(), True, True)[0], "pending")
        cases = [{"id": "first"}, {"id": "second"}]
        results = {case["id"]: case | {"status": "pass", "addon_content_sha256": "sha", "loader_version": "47"}
                   for case in cases}
        approvals = {("first", "sha", "47"), ("second", "old-sha", "47")}
        all_approved = approvals | {("second", "sha", "47")}
        self.assertEqual(status_for([{}], cases, results, approvals, False, True)[0], "pass")
        self.assertEqual(status_for([{}], cases, results, all_approved, False, True)[0], "verified")
        results["second"]["dependency_fingerprint"] = "geckolib-hash"
        self.assertEqual(status_for([{}], cases, results, all_approved, False, True)[0], "pass")
        with_dependencies = all_approved | {("second", "sha", "47", "geckolib-hash")}
        self.assertEqual(status_for([{}], cases, results, with_dependencies, False, True)[0], "verified")
        results["second"]["status"] = "pending"
        self.assertEqual(status_for([{}], cases, results, all_approved, False, True)[0], "pending")
        results["second"]["status"] = "fail"
        self.assertEqual(status_for([{}], cases, results, all_approved, False, True)[0], "fail")

    def test_report_separates_loaders_and_keeps_statuses_in_text_free_squares(self):
        config = read_json(CONFIG)
        files = [
            release("physics-lite", "itemphysiclite") | {"version": "1.8.9"},
            release("physics-full", "itemphysic") | {"version": "1.8.9", "loaders": ["fabric"]},
            release("weapon", "tacz") | {"version": "1.1.0"},
            release("unsupported-weapon", "tacz") | {
                "version": "1.2.0", "games": ["1.20.3"], "loaders": ["fabric"]},
        ]
        plan = make_plan(config, files, {})
        case, = plan["cases"]
        results = {case["id"]: {"id": case["id"], "status": "pass"}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "index.html"
            render(plan, results, [], path)
            page = path.read_text(encoding="utf-8")
        mod = page.split('id="itemphysiclite"', 1)[1].split('<details class="mod"', 1)[0]
        forge, fabric = mod.split('data-loader="fabric"', 1)
        self.assertIn('data-loader="forge"', forge)
        self.assertIn('data-version="1.8.9" data-available="yes"', forge)
        self.assertIn('data-version="1.8.9" data-available="no"', fabric)
        self.assertRegex(forge, r'class="square pass"[^>]+aria-label="1.20.1 · Forge · 1.8.9 · Запуск OK"[^>]*></button>')
        self.assertRegex(fabric, r'class="square absent"[^>]+aria-label="1.20.1 · Fabric · 1.8.9 · Нет релиза"[^>]*></button>')
        self.assertNotIn('<option>1.20.3</option>', page)
        self.assertNotIn('data-version="1.2.0"', page)

    def test_client_must_emit_the_exact_marker_and_exit_successfully(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for output, code, status in [("expected", 0, "pass"), ("other", 0, "fail"), ("expected", 1, "fail")]:
                with self.subTest(output=output, code=code):
                    script = f"print('[Render thread/INFO]: IPG_COMPAT_PASS {output}'); raise SystemExit({code})"
                    observed, _ = execute([sys.executable, "-c", script], root, root / "client.log", "expected", 5)
                    self.assertEqual(observed, status)

    def test_partial_shard_keeps_observations_and_reports_runner_errors(self):
        config = read_json(CONFIG)
        releases = [release("physics", "itemphysiclite"), release("weapon-a", "tacz"),
                    release("weapon-b", "tacz")]
        plan = make_plan(config, releases, {})
        plan["files"] = [file | {"version": "1.0"} for file in plan["files"]]
        first, second = plan["cases"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            addon = root / "addon.jar"
            with ZipFile(addon, "w") as archive:
                archive.writestr("test.class", b"code")
            output = root / "results"
            launcher = unittest.mock.Mock()
            with (patch.dict(sys.modules, {"minecraft_launcher_lib": launcher}),
                  patch("runner.prepare_profile", return_value=("forge-test", root)),
                  patch("runner.prepare_mods", side_effect=[([], {}), ValueError("download failed")]),
                  patch("runner.execute", return_value=("pass", "client exited")),
                  patch("builtins.print")):
                result = run(plan, "1.20.1-forge", 0, 1, addon, output, root, sys.executable, 30)
            self.assertEqual(result, {"pass": 1, "pending": 1})
            evidence = collect(output)
            self.assertEqual(evidence[first["id"]]["status"], "pass")
            self.assertEqual(evidence[second["id"]]["stage"], "mods")
            self.assertIn("download failed", evidence[second["id"]]["detail"])
            self.assertTrue((output / f"{second['id']}-runner.log").is_file())
            self.assertEqual(render(plan, evidence, [], root / "index.html"),
                             {"pass": 1, "pending": 1, "missing": 0})

    def test_retry_preserves_previous_observation_for_the_same_jar(self):
        case = "0" * 20
        original = {"id": case, "status": "pass", "run_attempt": 2, "addon_content_sha256": "sha",
                    "loader_version": "47"}
        interrupted = original | {"status": "pending", "run_attempt": 10}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_json(root / "results-attempt-2" / f"{case}.json", original)
            retry = root / "results-attempt-10" / f"{case}.json"
            write_json(retry, interrupted)
            self.assertEqual(collect(root)[case], original)
            write_json(retry, interrupted | {"addon_content_sha256": "new-jar"})
            self.assertEqual(collect(root)[case]["status"], "pending")
            write_json(retry, interrupted | {"status": "fail"})
            self.assertEqual(collect(root)[case]["status"], "fail")

    def test_profile_cache_is_reused_and_partial_restore_is_reinstalled(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            game = root / "versions" / "1.20.1"
            game.mkdir(parents=True)
            (game / "1.20.1.jar").touch()
            (root / "assets" / "objects").mkdir(parents=True)
            (root / "libraries").mkdir()
            installed = root / "versions" / "forge-test"
            installed.mkdir()
            marker = root / "installed-47.txt"
            marker.write_text("forge-test", encoding="utf-8")
            launcher = unittest.mock.Mock()
            loader = launcher.mod_loader.get_mod_loader.return_value
            loader.install.return_value = "forge-test"
            with patch("builtins.print"):
                install_profile(launcher, "forge", "1.20.1", root, "47", "java", root / "jars")
                loader.install.assert_called_once()
                (installed / "forge-test.json").touch()
                install_profile(launcher, "forge", "1.20.1", root, "47", "java", root / "jars")
                loader.install.assert_called_once()

    def test_visual_approval_survives_packaging_metadata_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            jar = Path(directory) / "test.jar"
            hashes = []
            for version, payload in [("commit-one", b"code"), ("commit-two", b"code"), ("commit-two", b"new-code")]:
                with ZipFile(jar, "w") as archive:
                    archive.writestr("test.class", payload)
                    archive.writestr("META-INF/MANIFEST.MF", f"Implementation-Version: {version}\n")
                hashes.append(addon_content_hash(jar))
            self.assertEqual(hashes[0], hashes[1])
            self.assertNotEqual(hashes[1], hashes[2])

    def test_published_guns_plus_plus_weapon_can_come_from_a_recipe_or_loot_table(self):
        with tempfile.TemporaryDirectory() as directory:
            jar = Path(directory) / "guns.jar"
            with ZipFile(jar, "w") as archive:
                archive.writestr("data/ggunz/loot_tables/items/gun_0.json", "{}")
            self.assertEqual(starter_weapon_arguments(jar), ["-Ditemphysicguns.smoke.loot=ggunz:items/gun_0"])
            components = {"minecraft:custom_data": {"gz_data": {"id": 0}}}
            item = {"id": "minecraft:carrot_on_a_stick", "components": components}
            with ZipFile(jar, "w") as archive:
                archive.writestr("data/thepa/recipe/gun_0.json", json.dumps({"result": item}))
            option, = starter_weapon_arguments(jar)
            self.assertEqual(json.loads(base64.b64decode(option.split("=", 1)[1])), item | {"count": 1})


if __name__ == "__main__":
    unittest.main()
