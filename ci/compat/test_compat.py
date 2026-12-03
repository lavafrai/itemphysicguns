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

from catalog import CONFIG, case_shards, curseforge_files, github_files, make_plan, read_json, shortlist, targets, write_json
from compat import build, build_matrix
from compat import test_matrix as smoke_jobs
from dependencies import DependencyError, inspect, range_matches, resolve
from portable import MAVEN_CENTRAL, MAVEN_MIRROR, compile_libraries, download
from report import collect, render, status_for
from runner import (addon_content_hash, execute, install_profile, physics_probe_addon, run,
                    stage_tacz_gun_pack, starter_weapon_arguments, verify_physics_floor)


def release(identifier, mod, channel="release", requires=()):
    return {"id": identifier, "project": mod, "mod": mod, "games": ["1.20.1"],
            "loaders": ["forge"], "channel": channel, "date": identifier, "requires": requires,
            "version": {"itemphysic": "1.6.9", "itemphysiclite": "1.6.1"}.get(mod, "1.0")}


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

    def test_maven_platform_suffix_satisfies_the_published_dependency_floor(self):
        self.assertTrue(range_matches("2.5.1-forge-mc1.20.1", "[2.5.1,)", "forge"))
        self.assertTrue(range_matches("2.5.1.1-neoforge-mc1.21.1", "[2.5.1.1,)", "neoforge"))
        self.assertFalse(range_matches("2.5.1-forge-mc1.20.1", ">=2.5.1", "fabric"))
        self.assertFalse(range_matches("2.5.1-beta", "[2.5.1,)", "forge"))

    def test_kotlin_language_loader_is_a_client_dependency(self):
        manifest = 'modLoader = "kotlinforforge"\nloaderVersion = "[5.8.0,)"\n[[mods]]\nmodId = "superbwarfare"\n'
        with tempfile.TemporaryDirectory() as directory:
            jar = Path(directory) / "weapon.jar"
            with ZipFile(jar, "w") as archive:
                archive.writestr("META-INF/neoforge.mods.toml", manifest)
            _, requirements, _ = inspect(jar, "neoforge")
        requirement, = requirements
        self.assertEqual((requirement.owner, requirement.mod, requirement.ranges),
                         ("superbwarfare", "kotlinforforge", ("[5.8.0,)",)))

    def test_public_curseforge_lists_and_downloads_files_without_an_api_key(self):
        release_info = {"fileName": "itemphysic-1.8.9-mc1.20.1.jar", "displayName": "1.8.9",
                        "gameVersions": ["1.20.1", "Forge"], "releaseType": 1,
                        "dateCreated": "2025-01-01T00:00:00Z", "totalDownloads": 12000}
        pages = [
            {"data": [release_info | {"id": 100}], "pagination": {"pageSize": 1, "totalCount": 2}},
            {"data": [release_info | {"id": 101}], "pagination": {"pageSize": 1, "totalCount": 2}},
        ]
        with patch("catalog.get_json", side_effect=pages) as fetch:
            releases = list(curseforge_files(258587, None, ["1.20.1"]))
        self.assertIn("pageIndex=1", fetch.call_args.args[0])
        self.assertEqual([row["id"] for row in releases], ["cf:100", "cf:101"])
        self.assertEqual(releases[0]["url"], "https://www.curseforge.com/api/v1/mods/258587/files/100/download")
        self.assertEqual(releases[0]["downloads"], 12000)

    def test_every_target_has_a_build_recipe_and_a_pinned_loader(self):
        recipes = list(targets(read_json(CONFIG)))
        self.assertEqual({target["id"] for target in recipes}, {
            "1.20.1-forge", "1.20.1-fabric", "1.21.1-fabric", "1.21.1-neoforge",
            "1.21.11-fabric", "1.21.11-neoforge", "26.3-fabric", "26.3-neoforge",
        })
        self.assertEqual(len(build_matrix({"targets": recipes}, "")["include"]), 7)
        self.assertTrue(all(target["build"]["loader_version"] for target in recipes))

    def test_single_target_smoke_uses_the_shared_artifact_and_only_runs_pinned_pairs(self):
        config = read_json(CONFIG)
        target = "26.3-neoforge"
        config["smoke"][target] = {"weapon": "weapon", "physics": ["full", "lite"]}
        files = [release(identifier, mod) | {"games": ["26.3"], "loaders": ["neoforge"]}
                 for identifier, mod in (("weapon", "tacz"), ("other", "tacz"),
                                         ("full", "itemphysic"), ("lite", "itemphysiclite"))]
        plan = make_plan(config, files, {}, suite="smoke", only=target)
        self.assertEqual({(case["weapon"], case["physics"]) for case in plan["cases"]},
                         {("weapon", "full"), ("weapon", "lite")})
        artifact_id = "26.3-fabric-neoforge"
        self.assertEqual(smoke_jobs(plan, "", 30)["include"][0]["artifact_id"], artifact_id)
        self.assertEqual({variant["id"] for variant in plan["artifacts"][artifact_id]},
                         {"26.3-fabric", "26.3-neoforge"})
        with patch("portable.build_port") as compile_port:
            build(plan, target, Path("addon.jar"))
        self.assertEqual(compile_port.call_args.kwargs["variants"], plan["artifacts"][artifact_id])
        with self.assertRaisesRegex(ValueError, "smoke releases unavailable: lite"):
            make_plan(config, files[:-1], {}, suite="smoke", only=target)

    def test_port_releases_include_selected_game_inside_a_wider_range(self):
        assets = [{"name": "tacz-fabric-1.21-to-1.21.1.jar", "id": 42, "browser_download_url": "https://example.test/a"}]
        with patch("catalog.get_json", return_value=[
            {"tag_name": "v1", "published_at": "2026-01-01", "prerelease": False, "assets": assets}
        ]):
            port, = github_files("example/tacz", ["1.20.1", "1.21.1", "1.21.11"])
        self.assertEqual(port["games"], ["1.21.1"])

    def test_shortlist_combines_mirror_counts_and_keeps_latest_stable(self):
        files = [
            release("mr:older", "tacz") | {"version": "1.0", "downloads": 20, "filename": "old.jar", "size": 20,
                                          "date": "2025-01-01"},
            release("cf:older", "tacz") | {"version": "1.0", "downloads": 90, "filename": "old.jar", "size": 20,
                                          "date": "2025-02-01"},
            release("cf:recent", "tacz") | {"version": "2.0", "downloads": 37, "date": "2025-06-01"},
            release("mr:newest", "tacz") | {"version": "3.0", "date": "2025-10-01"},
            release("gh:prerelease", "tacz", "beta") | {"version": "4.0", "downloads": 1, "date": "2025-12-01"},
        ]
        self.assertEqual(shortlist(files, 2), {
            "mr:older": {"downloads": 110, "reasons": ["popular"]},
            "cf:recent": {"downloads": 37, "reasons": ["popular"]},
            "mr:newest": {"downloads": None, "reasons": ["latest"]},
        })
        self.assertEqual(shortlist(files[-1:], 3)["gh:prerelease"]["reasons"], ["latest", "popular"])

    def test_planner_crosses_selected_releases_and_keeps_exact_dependencies(self):
        config = read_json(CONFIG)
        files = [
            release("physics-full", "itemphysic", requires=[("creativecore", "core-old")]),
            release("physics-lite", "itemphysiclite"),
            release("weapon-new", "tacz") | {"version": "2.0"},
            release("weapon-old", "tacz", "alpha") | {"version": "1.0", "downloads": 1000},
            release("weapon-middle", "tacz") | {"version": "1.5", "date": "weapon-middle"},
            release("core-recent", "creativecore"),
            release("core-old", "creativecore") | {"games": ["1.20"]},
        ]
        plan = make_plan(config, files, {})
        self.assertEqual(len(plan["targets"]), 8)
        self.assertEqual(len(plan["minecraft"]), 4)
        cases = plan["cases"]
        self.assertEqual({key for case in cases for key in case["covers"]},
                         {"weapon-new", "weapon-old"})
        self.assertNotIn("weapon-middle", plan["selection"]["1.20.1-forge"])
        self.assertEqual(len(cases), 4)
        for case in cases:
            if case["physics"] == "physics-full":
                self.assertEqual(case["dependencies"], ["core-old"])
        self.assertEqual(len(smoke_jobs(plan, "", 1)["include"]), 2)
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
        self.assertEqual(len(build_matrix(plan, "")["include"]), 7)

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
            release("physics-lite", "itemphysiclite"),
            release("physics-full", "itemphysic") | {"version": "1.8.9", "loaders": ["fabric"]},
            release("physics-other", "itemphysic") | {
                "version": "1.8.9", "games": ["1.21.1", "1.21.11"], "loaders": ["fabric", "neoforge"]},
            release("weapon", "tacz") | {"version": "1.1.0", "downloads": 1234},
            release("weapon-fabric", "tacz") | {"version": "1.2.1", "loaders": ["fabric"]},
            release("weapon-new", "tacz") | {"version": "1.3.0", "games": ["1.21.1"], "loaders": ["fabric"]},
            release("weapon-alpha", "tacz", "alpha") | {
                "version": "1.2.1", "games": ["1.21.1"], "loaders": ["fabric"]},
            release("unselected-weapon", "tacz", "alpha") | {"version": "0.9.9"},
            release("unsupported-weapon", "tacz") | {
                "version": "1.2.0", "games": ["1.20.3"], "loaders": ["fabric"]},
        ]
        plan = make_plan(config, files, {})
        results = {case["id"]: {"id": case["id"], "status": "pass"} for case in plan["cases"]
                   if case["weapon"] != "weapon-new"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "index.html"
            render(plan, results, [], path)
            page = path.read_text(encoding="utf-8")
        mod = page.split('id="tacz"', 1)[1].split('<details class="mod"', 1)[0]
        forge, fabric = mod.split('data-loader="fabric"', 1)
        self.assertIn('data-loader="forge"', forge)
        self.assertNotIn('id="itemphysiclite"', page)
        self.assertIn('<details class="coverage"><summary>Совместимость ItemPhysic</summary>', page)
        self.assertIn('data-version="1.1.0"', forge)
        self.assertNotIn('data-version="1.1.0"', fabric)
        self.assertNotIn('data-version="1.2.1"', forge)
        self.assertNotIn('data-loader="neoforge"', mod)
        self.assertNotIn('data-minecraft="1.21.11"', fabric)
        self.assertRegex(forge, r'class="square pass"[^>]+aria-label="1.20.1 · Forge · 1.1.0 · Запуск OK"[^>]*></button>')
        self.assertRegex(fabric, r'<td data-status="pending"><button[^>]+aria-label="1.21.1 · Fabric · 1.3.0 · Нет результата"')
        self.assertRegex(fabric, r'class="square absent"[^>]+aria-label="1.20.1 · Fabric · 1.3.0 · Нет релиза"[^>]*></button>')
        self.assertIn('<td title="Выпуск вне плана."></td>', fabric)
        self.assertNotIn('href="#pointblank"', page)
        self.assertNotIn('<option>1.20.3</option>', page)
        self.assertNotIn('data-version="1.2.0"', page)
        self.assertNotIn('data-version="0.9.9"', page)
        self.assertIn('Скачиваний 1 234.', page)

    def test_latest_weapon_cases_keep_minimum_and_latest_checks_in_their_shard(self):
        config = read_json(CONFIG)
        t = "1.20.1-forge"
        releases = [
            release("minimum", "itemphysic") | {"version": "1.8.9"},
            release("newest", "itemphysic") | {"version": "1.8.17"},
            release("older", "itemphysic") | {"version": "1.8.8"},
            release("lite", "itemphysiclite"),
            release("weapon-new", "tacz") | {"version": "2.0"},
            release("weapon-old", "tacz") | {"version": "1.0", "downloads": 100},
        ]
        with patch("catalog.physics_floors", return_value={"itemphysic": "1.8.9", "itemphysiclite": "1.6.1"}):
            plan = make_plan(config, releases, {}, only=t)
            physics_only = make_plan(config, releases, {}, suite="physics", only=t)
        checks = plan["physics_checks"][t]["itemphysic"]
        phases = {case["id"]: case for case in plan["cases"]}
        self.assertEqual(phases[checks["minimum"]]["physics"], "minimum")
        self.assertEqual(phases[checks["previous"]]["physics_probe"], "itemphysic")
        self.assertEqual(phases[checks["latest"]]["requires_pass"], [checks["minimum"]])
        for shard in case_shards(plan["cases"], 2):
            ids = [case["id"] for case in shard]
            for case in shard:
                self.assertTrue(set(case.get("requires_pass", [])) <= set(ids[:ids.index(case["id"])]))
        self.assertEqual(len(physics_only["cases"]), 4)
        self.assertTrue(all(not case["covers"] for case in physics_only["cases"]))

    def test_floor_probe_changes_only_the_chosen_physics_dependency(self):
        source = (CONFIG.parents[2] / "src/main/resources/META-INF/mods.toml").read_bytes()
        data = io.BytesIO()
        manifest = "META-INF/mods.toml"
        with ZipFile(data, "w") as archive:
            archive.writestr(manifest, source)
            archive.writestr("class.class", b"unchanged")
        verify_physics_floor(data.getvalue(), "forge", {"family": "itemphysic", "minimum": "1.6.9"})
        with self.assertRaisesRegex(ValueError, "в плане 1.8.8"):
            verify_physics_floor(data.getvalue(), "forge", {"family": "itemphysic", "minimum": "1.8.8"})
        with ZipFile(io.BytesIO(physics_probe_addon(data.getvalue(), "forge", "itemphysic"))) as archive:
            self.assertEqual(archive.read("class.class"), b"unchanged")
            text = archive.read(manifest).decode().replace("\r\n", "\n")
            self.assertIn('modId="itemphysic"\n    mandatory=false\n    versionRange="[0,)"', text)
            self.assertIn('versionRange="[1.6.1,)"', text)

    def test_client_must_emit_the_exact_marker_and_exit_successfully(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for output, code, status in [("expected", 0, "pass"), ("other", 0, "fail"), ("expected", 1, "fail")]:
                with self.subTest(output=output, code=code):
                    script = f"print('[Render thread/INFO]: IPG_COMPAT_PASS {output}'); raise SystemExit({code})"
                    observed, _ = execute([sys.executable, "-c", script], root, root / "client.log", "expected", 5)
                    self.assertEqual(observed, status)

    def test_forge_error_screen_does_not_wait_for_the_client_timeout(self):
        messages = ("[ne.mi.cl.lo.ClientModLoader/]: Crash report saved to crash.txt",
                    "#@!@# Game crashed! Crash report saved to: #@!@# crash.txt")
        for message in messages:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                script = f"import time; print({message!r}, flush=True); time.sleep(60)"
                status, detail = execute([sys.executable, "-c", script], root, root / "client.log", "case", 10)
                self.assertEqual(status, "fail")
                self.assertIn("crash report", detail)

    def test_partial_shard_keeps_observations_and_reports_runner_errors(self):
        config = read_json(CONFIG)
        releases = [release("physics", "itemphysiclite"),
                    release("weapon-a", "tacz") | {"version": "1.0", "downloads": 10},
                    release("weapon-b", "tacz") | {"version": "1.1"}]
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
                  patch("runner.verify_physics_floor"),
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

    def test_failed_physics_minimum_blocks_latest_and_weapon_profiles(self):
        config = read_json(CONFIG)
        releases = [
            release("lite-min", "itemphysiclite"),
            release("lite-new", "itemphysiclite") | {"version": "1.6.13"},
            release("weapon-new", "tacz") | {"version": "2.0", "date": "2026-01-01"},
            release("weapon-old", "tacz") | {"version": "1.0", "downloads": 20, "date": "2025-01-01"},
        ]
        target = "1.20.1-forge"
        plan = make_plan(config, releases, {}, only=target)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            addon = root / "addon.jar"
            with ZipFile(addon, "w") as archive:
                archive.writestr("test.class", b"code")
            output = root / "results"
            with (patch.dict(sys.modules, {"minecraft_launcher_lib": unittest.mock.Mock()}),
                  patch("runner.prepare_profile", return_value=("forge-test", root)),
                  patch("runner.verify_physics_floor"),
                  patch("runner.prepare_mods", return_value=([], {})) as prepare,
                  patch("runner.execute", return_value=("fail", "client crashed")),
                  patch("builtins.print")):
                counts = run(plan, target, 0, 1, addon, output, root, sys.executable, 30)
            self.assertEqual(counts, {"fail": 1, "pending": 2})
            prepare.assert_called_once()
            results = collect(output)
            minimum, latest, weapon = plan["cases"]
            self.assertEqual(results[minimum["id"]]["status"], "fail")
            self.assertEqual(results[latest["id"]]["stage"], "physics")
            self.assertEqual(results[weapon["id"]]["stage"], "physics")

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

    def test_tacz_port_stages_only_its_bundled_gun_pack(self):
        prefix = "assets/tacz/custom/tacz_default_gun/"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            jar = root / "tacz.jar"
            files = {"gunpack.meta.json": b'{"namespace":"tacz"}',
                     "data/tacz/index/guns/m870.json": b'{"type":"shotgun"}'}
            with ZipFile(jar, "w") as archive:
                for path, data in files.items():
                    archive.writestr(prefix + path, data)
                archive.writestr("META-INF/neoforge.mods.toml", "unrelated")
            game = root / "game"
            self.assertEqual(stage_tacz_gun_pack(jar, game), "tacz_default_gun")
            pack = game / "tacz/tacz_default_gun"
            self.assertEqual({path.relative_to(pack).as_posix(): path.read_bytes()
                              for path in pack.rglob("*") if path.is_file()}, files)

            with ZipFile(jar, "w") as archive:
                archive.writestr(prefix + "gunpack.meta.json", files["gunpack.meta.json"])
                archive.writestr(prefix + "../../escape", "unrelated")
            with self.assertRaisesRegex(ValueError, "Invalid path"):
                stage_tacz_gun_pack(jar, root / "invalid")
            self.assertFalse((root / "invalid/escape").exists())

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
