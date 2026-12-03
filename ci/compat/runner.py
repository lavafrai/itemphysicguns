"""Install a production Minecraft profile and run each artifact in its own game directory."""

import base64
import hashlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import time
import traceback
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile, is_zipfile

from catalog import CONFIG, HEADERS, case_shards, read_json, write_json
from dependencies import dependency_catalog, physics_floors, resolve


def obtain_jar(url, cache, hashes=None):
    if not url or not url.startswith("https://"):
        raise ValueError(f"No public HTTPS download for {url or 'this release'}")
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / (hashlib.sha256(url.encode()).hexdigest() + ".jar")
    if not path.exists():
        with TemporaryDirectory(dir=cache) as download:
            temporary = Path(download) / "download.jar"
            for attempt in range(3):
                try:
                    with urlopen(Request(url, headers=HEADERS), timeout=90) as response, temporary.open("wb") as file:
                        shutil.copyfileobj(response, file)
                    break
                except OSError as error:
                    retry = not isinstance(error, HTTPError) or error.code == 429 or error.code >= 500
                    if attempt == 2 or not retry:
                        raise OSError(f"{url}: {error}") from error
                    time.sleep(2 ** attempt)
            if not is_zipfile(temporary):
                raise ValueError(f"Download is not a JAR: {url}")
            try:
                temporary.replace(path)
            except PermissionError:
                if not path.is_file():
                    raise
    for algorithm, expected in (hashes or {}).items():
        if expected:
            with path.open("rb") as file:
                if hashlib.file_digest(file, algorithm).hexdigest() != expected.lower():
                    path.unlink()
                    raise ValueError(f"{algorithm} mismatch for {url}")
    return path


def prepare_mods(case, by_id, target, catalog, addon, addon_bytes, cache, destination):
    def fetch(release):
        return obtain_jar(release["url"], cache, {"sha1": release.get("sha1"), "sha256": release.get("sha256")})

    weapon_release = by_id[case["weapon"]]
    weapon = fetch(weapon_release)
    primary = [weapon, fetch(by_id[case["physics"]])] if case["physics"] else [weapon]
    libraries = {by_id[identifier]["mod"]: fetch(by_id[identifier]) for identifier in case["dependencies"]}
    runtime = [obtain_jar(url, cache) for url in dict.fromkeys(case["runtime"])]
    if missing := case.get("missing_dependencies"):
        print(f"{case['id']}: unresolved catalog references: {', '.join(missing)}; checking JAR manifests",
              flush=True)
    changes = resolve([addon, *primary, *runtime], libraries, catalog, target["loader"], fetch)
    destination.mkdir()
    (destination / "itemphysicguns.jar").write_bytes(addon_bytes)
    for index, jar in enumerate(dict.fromkeys([*primary, *libraries.values(), *runtime])):
        shutil.copyfile(jar, destination / f"dependency-{index}.jar")
    resolved = {}
    if target["loader"] == "neoforge" and weapon_release.get("source") == "fxderico/tacz-port":
        if pack := stage_tacz_gun_pack(weapon, destination.parent):
            resolved["tacz_gun_pack"] = pack
            print(f"{case['id']}: installed bundled TaCZ gun pack {pack}", flush=True)
    if changes:
        for project, release in changes.items():
            with libraries[project].open("rb") as jar:
                release["sha256"] = hashlib.file_digest(jar, "sha256").hexdigest()
        resolved["resolved_dependencies"] = changes
        identities = {project: {field: release[field] for field in ("id", "version", "sha256")}
                      for project, release in changes.items()}
        resolved["dependency_fingerprint"] = hashlib.sha256(
            json.dumps(identities, sort_keys=True).encode("utf-8")).hexdigest()
        print(f"{case['id']}: dependencies from JAR manifests: "
              + ", ".join(f"{project} {release['version']}" for project, release in changes.items()), flush=True)
    return (starter_weapon_arguments(weapon) if case.get("loot") else []), resolved


def stage_tacz_gun_pack(weapon_jar, game_directory):
    """Provide the bundled pack when the NeoForge port does not export it."""
    pack = "tacz_default_gun"
    prefix = f"assets/tacz/custom/{pack}/"
    with ZipFile(weapon_jar) as jar:
        if prefix + "gunpack.meta.json" not in jar.namelist():
            return None
        directory = game_directory / "tacz" / pack
        for entry in jar.infolist():
            if entry.is_dir() or not entry.filename.startswith(prefix):
                continue
            parts = entry.filename.removeprefix(prefix).split("/")
            if any(not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]*", part) or part.endswith(".")
                   for part in parts):
                raise ValueError(f"Invalid path in the bundled TaCZ gun pack: {entry.filename}")
            path = directory.joinpath(*parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            with jar.open(entry) as source, path.open("xb") as target:
                shutil.copyfileobj(source, target)
    return pack


def starter_weapon_arguments(weapon_jar):
    with ZipFile(weapon_jar) as weapon:
        for prefix in ("items/gun_0", "gun_0"):
            pattern = rf"data/(ggunz|thepa)/loot_tables?/{prefix}\.json"
            for entry in weapon.namelist():
                if match := re.fullmatch(pattern, entry):
                    return [f"-Ditemphysicguns.smoke.loot={match.group(1)}:{prefix}"]
        for entry in weapon.namelist():
            if re.fullmatch(r"data/(ggunz|thepa)/recipes?/gun_0\.json", entry):
                result = json.loads(weapon.read(entry))["result"]
                components = result.get("components", {})
                if "gz_data" in components.get("minecraft:custom_data", {}):
                    stack = {"id": result["id"], "count": result.get("count", 1), "components": components}
                    nbt = json.dumps(stack, ensure_ascii=False, separators=(",", ":"))
                    encoded = base64.b64encode(nbt.encode("utf-8")).decode("ascii")
                    return [f"-Ditemphysicguns.smoke.recipe={encoded}"]
    raise ValueError("The Guns++ release has no recognized starter weapon")


def smoke_environment():
    # CI runs external mod JARs. Only pass runtime settings needed by the local client.
    names = {
        "PATH", "JAVA_HOME", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SYSTEMROOT", "WINDIR",
        "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR",
        "LIBGL_ALWAYS_SOFTWARE", "GALLIUM_DRIVER", "VK_ICD_FILENAMES", "VK_DRIVER_FILES",
        "LD_LIBRARY_PATH", "PULSE_SERVER", "ALSOFT_DRIVERS",
    }
    return {key: value for key, value in os.environ.items() if key.upper() in names}


def execute(command, cwd, out, case, timeout):
    with out.open("wb") as log, out.open("rb") as diagnostics:
        process = subprocess.Popen(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                   env=smoke_environment(), start_new_session=os.name != "nt")
        # Forge and NeoForge can leave their error screen open after saving the crash report.
        crash_messages = (b"ClientModLoader/]: Crash report saved to ", b"Game crashed! Crash report saved to:")
        tail_size = max(map(len, crash_messages)) - 1
        tail = b""
        deadline = time.monotonic() + timeout
        try:
            while process.poll() is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return "fail", f"Клиент не завершил проверку за {timeout} с."
                try:
                    process.wait(timeout=min(2, remaining))
                except subprocess.TimeoutExpired:
                    chunk = tail + diagnostics.read()
                    if any(message in chunk for message in crash_messages):
                        return "fail", "Загрузчик завершил загрузку с ошибкой и сохранил crash report."
                    tail = chunk[-tail_size:]
            exit_code = process.returncode
        finally:
            if process.poll() is None:
                try:
                    if os.name == "nt":
                        process.kill()
                    else:
                        os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
    marker = re.compile(r"(?:^|\]:\s*)IPG_COMPAT_PASS " + re.escape(case) + r"\s*$")
    with out.open(encoding="utf-8", errors="replace") as log:
        passed = any(marker.search(line) for line in log)
    if exit_code:
        return "fail", f"Клиент завершился с кодом {exit_code}."
    if not passed:
        return "fail", "Клиент завершился без подтверждения, что миксин обработал предмет."
    return "pass", "Мир открылся, миксин применил позу, клиент завершился штатно."


def install_profile(launcher, loader_id, minecraft, directory, version, java, cache):
    cached = directory / f"installed-{version}.txt"
    if cached.is_file():
        installed = cached.read_text(encoding="utf-8").strip()
        if ((directory / "versions" / installed / f"{installed}.json").is_file()
                and (directory / "versions" / minecraft / f"{minecraft}.jar").is_file()
                and (directory / "assets" / "objects").is_dir()
                and (directory / "libraries").is_dir()):
            print(f"Using installed profile {installed}", flush=True)
            return installed
    for attempt in range(3):
        try:
            if loader_id == "neoforge":
                # The launcher's NeoForge lookup assumes the pre-26 version scheme.
                launcher.install.install_minecraft_version(minecraft, directory)
                launcher.vanilla_launcher.create_empty_vanilla_launcher_profiles_file(directory)
                url = ("https://maven.neoforged.net/releases/net/neoforged/neoforge/"
                       f"{version}/neoforge-{version}-installer.jar")
                installer = obtain_jar(url, cache)
                result = subprocess.run([java, "-jar", str(installer.resolve()), "--install-client", str(directory)],
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                        errors="replace", timeout=600)
                if result.returncode:
                    raise ValueError("NeoForge installer exited unsuccessfully: " + result.stdout[-2000:])
                installed = f"neoforge-{version}"
            else:
                loader = launcher.mod_loader.get_mod_loader(loader_id)
                installed = loader.install(minecraft, directory, loader_version=version, java=java)
            cached.write_text(installed, encoding="utf-8")
            return installed
        except (OSError, subprocess.TimeoutExpired) as error:
            if attempt == 2:
                raise
            print(f"Retrying profile installation after {error}", flush=True)
            time.sleep(2 ** attempt)


def addon_content_hash(addon):
    digest = hashlib.sha256()
    with ZipFile(addon) as jar:
        for entry in sorted(jar.infolist(), key=lambda item: item.filename):
            if entry.is_dir():
                continue
            data = jar.read(entry)
            if entry.filename == "META-INF/MANIFEST.MF":
                # The Forge build embeds the Git commit and packaging time here.
                data = b"\n".join(line for line in data.splitlines() if not line.lower().startswith(
                    (b"implementation-version:", b"implementation-timestamp:")
                ))
            digest.update(entry.filename.encode() + b"\0")
            digest.update(hashlib.sha256(data).digest())
    return digest.hexdigest()


def java_executable(java):
    if java is None:
        executable = "java.exe" if os.name == "nt" else "java"
        java_home = os.environ.get("JAVA_HOME")
        installed_java = Path(java_home, "bin", executable) if java_home else None
        java = str(installed_java) if installed_java and installed_java.is_file() else executable
    return shutil.which(java) or java


def prepare_profile(target, cache, java):
    import minecraft_launcher_lib as launcher

    game_home = (cache / "minecraft" / target["id"]).resolve()
    game_home.mkdir(parents=True, exist_ok=True)
    version = target["build"]["loader_version"]
    started = time.monotonic()
    print(f"Preparing {target['id']} ({version})", flush=True)
    installed = install_profile(launcher, target["loader"], target["minecraft"], game_home,
                                version, java, cache / "jars")
    print(f"Profile ready in {time.monotonic() - started:.1f}s", flush=True)
    return installed, game_home


def physics_probe_addon(data, loader, family):
    manifest = "META-INF/mods.toml" if loader == "forge" else "META-INF/neoforge.mods.toml"
    result = io.BytesIO()
    with ZipFile(io.BytesIO(data)) as original, ZipFile(result, "w") as archive:
        source = original.read(manifest).decode("utf-8-sig")
        blocks = re.split(r"(?m)(?=^\[\[)", source)
        for index, block in enumerate(blocks):
            if (block.startswith('[[dependencies') and
                    re.search(rf'^\s*modId\s*=\s*"{re.escape(family)}"', block, re.M)):
                blocks[index] = re.sub(r'(?m)^(\s*versionRange\s*=\s*)"[^"]+"', r'\1"[0,)"', block)
        modified = "".join(blocks)
        if source == modified:
            raise ValueError(f"No dependency range to relax for {family}")
        for entry in original.infolist():
            contents = modified.encode() if entry.filename == manifest else original.read(entry)
            archive.writestr(entry, contents)
    return result.getvalue()


def verify_physics_floor(data, loader, expected):
    family = expected["family"]
    with ZipFile(io.BytesIO(data)) as archive:
        if loader == "fabric":
            depends = json.loads(archive.read("fabric.mod.json")).get("depends", {})
            constraint = depends.get(family)
            actual = constraint.removeprefix(">=") if isinstance(constraint, str) else constraint
        else:
            manifest = "META-INF/mods.toml" if loader == "forge" else "META-INF/neoforge.mods.toml"
            actual = physics_floors(archive.read(manifest).decode("utf-8-sig")).get(family)
    if actual != expected["minimum"]:
        raise ValueError(f"{family}: в JAR указан минимум {actual}, в плане {expected['minimum']}")


def run(plan, target_id, shard, shards, addon, output, cache, java, timeout, only_case=None):
    output.mkdir(parents=True, exist_ok=True)
    matches = [case for case in plan["cases"] if case["target"] == target_id]
    if only_case:
        requested = next((case for case in matches if case["id"] == only_case), None)
        if requested is None:
            raise ValueError(f"Unknown case {only_case} for {target_id}")
        needed = {only_case, *requested.get("requires_pass", [])}
        pending = [case for case in matches if case["id"] in needed]
    else:
        pending = case_shards(matches, shards)[shard]
    if not pending:
        return Counter()
    target = next(item for item in plan["targets"] if item["id"] == target_id)
    if not target["build"]:
        raise ValueError(f"No build recipe for {target_id}")
    context = {"target": target_id, "shard": shard, "shards": shards,
               "loader_version": target["build"]["loader_version"],
               "run_attempt": int(os.environ.get("GITHUB_RUN_ATTEMPT", "0"))}
    started = time.monotonic()
    print(f"{target_id} shard {shard + 1}/{shards}, {len(pending)} cases", flush=True)
    stage = "addon"
    try:
        java = java_executable(java)
        addon_bytes = addon.read_bytes()
        context["addon_sha256"] = hashlib.sha256(addon_bytes).hexdigest()
        context["addon_content_sha256"] = addon_content_hash(io.BytesIO(addon_bytes))
        stage = "profile"
        installed, game_home = prepare_profile(target, cache, java)
        import minecraft_launcher_lib as launcher
    except Exception as error:
        traceback.print_exc()
        for case in pending:
            write_json(output / f"{case['id']}.json", context | {
                "id": case["id"], "status": "pending", "stage": stage,
                "duration_seconds": round(time.monotonic() - started, 1),
                "detail": f"Ошибка раннера на этапе {stage}: {error}",
            })
        return Counter(pending=len(pending))
    by_id = {file["id"]: file for file in plan["files"]}
    catalog = dependency_catalog(plan["files"], target, read_json(CONFIG))
    counts = Counter()
    passed = set()
    for index, case in enumerate(pending, 1):
        case_key = case["id"]
        case_started = time.monotonic()
        if blocked := set(case.get("requires_pass", [])) - passed:
            detail = f"Не пройдена базовая проверка ItemPhysic. Профили {', '.join(sorted(blocked))}."
            write_json(output / f"{case_key}.json", context | {
                "id": case_key, "status": "pending", "stage": "physics", "duration_seconds": 0, "detail": detail,
            })
            counts["pending"] += 1
            print(f"[{index}/{len(pending)}] {target_id} {case_key} pending: {detail}", flush=True)
            continue
        with TemporaryDirectory(prefix="ipg-case-") as directory:
            cwd = Path(directory).resolve()
            result = context | {"id": case_key, "status": "pending", "stage": "mods",
                                "detail": "Прогон прерван до результата."}
            try:
                # The accessibility onboarding screen can speak even when the narrator is off.
                (cwd / "options.txt").write_text(
                    "onboardAccessibility:false\nnarrator:0\nsoundCategory_master:0.0\n", encoding="utf-8")
                # The loader splash screen is optional and its GLFW context can race the client on CI.
                if target["loader"] == "neoforge":
                    config = cwd / "config"
                    config.mkdir()
                    (config / "fml.toml").write_text("earlyWindowControl = false\n", encoding="utf-8")
                if expected := case.get("expected_physics_floor"):
                    verify_physics_floor(addon_bytes, target["loader"], expected)
                case_addon, case_bytes = addon, addon_bytes
                if family := case.get("physics_probe"):
                    case_addon = cwd / "probe.jar"
                    case_bytes = physics_probe_addon(addon_bytes, target["loader"], family)
                    case_addon.write_bytes(case_bytes)
                    result["probe_addon_sha256"] = hashlib.sha256(case_bytes).hexdigest()
                spawn_options, resolved = prepare_mods(case, by_id, target, catalog, case_addon, case_bytes,
                                                       cache / "jars", cwd / "mods")
                result.update(resolved)
                options = launcher.utils.generate_test_options()
                options.update({
                    "gameDirectory": str(cwd), "executablePath": java,
                    "disableMultiplayer": True, "disableChat": True,
                    "customResolution": True, "resolutionWidth": "640", "resolutionHeight": "480",
                    "jvmArguments": [
                        "-Xmx3G", "-Dgeckolib.disable_examples=true",
                        f"-Ditemphysicguns.smoke.mod={case['namespace']}",
                        f"-Ditemphysicguns.smoke.id={case_key}",
                        f"-Ditemphysicguns.smoke.physics={str(bool(case['physics'])).lower()}",
                    ] + spawn_options,
                })
                command = launcher.command.get_minecraft_command(installed, game_home, options)
                result["stage"] = "client"
                result["status"], result["detail"] = execute(command, cwd, output / f"{case_key}.log", case_key, timeout)
            except Exception as error:
                with (output / f"{case_key}-runner.log").open("w", encoding="utf-8") as log:
                    traceback.print_exc(file=log)
                result.update(status="pending", detail=f"Ошибка раннера на этапе {result['stage']}: {error}")
            finally:
                result["duration_seconds"] = round(time.monotonic() - case_started, 1)
                write_json(output / f"{case_key}.json", result)
            try:
                reports = cwd / "crash-reports"
                if reports.is_dir():
                    shutil.copytree(reports, output / f"{case_key}-crashes", dirs_exist_ok=True)
                for crash in cwd.glob("hs_err_pid*.log"):
                    shutil.copyfile(crash, output / f"{case_key}-{crash.name}")
            except OSError as error:
                print(f"{case_key}: could not copy crash reports: {error}", flush=True)
            status = result["status"]
            if status == "pass":
                passed.add(case_key)
            counts[status] += 1
            print(f"[{index}/{len(pending)}] {target_id} {case_key} {status} "
                  f"({result['duration_seconds']:.1f}s): {result['detail']}", flush=True)
    print(f"{target_id} shard {shard + 1}/{shards}: {dict(counts)} in {time.monotonic() - started:.1f}s", flush=True)
    return counts
