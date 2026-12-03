"""Discover published files and prepare isolated compatibility test cases."""

import hashlib
import json
import os
import re
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from dependencies import numeric_version, physics_floors

CONFIG = Path(__file__).with_name("targets.json")
HEADERS = {"User-Agent": "lavafrai/itemphysicguns compatibility runner"}
LOADERS = ("forge", "neoforge", "fabric")
PORT_ASSET = re.compile(r"tacz-(forge|neoforge|fabric)-([\d.]+)(?:-to-([\d.]+))?\.jar")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(value, file, indent=2, ensure_ascii=False)
            file.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def get_json(url, headers=None):
    request = Request(url, headers=HEADERS | (headers or {}))
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as reply:
                return json.load(reply)
        except HTTPError as error:
            if attempt == 2 or error.code not in {429, 500, 502, 503, 504}:
                raise
        except OSError:
            if attempt == 2:
                raise
        time.sleep(2 ** attempt)


def targets(config):
    games = config["minecraft"]
    artifact_ids = {target: artifact for artifact, members in config["shared_artifacts"].items()
                    for target in members}
    for loader in LOADERS:
        for game in games:
            loader_version = config["loaders"][loader].get(game)
            if loader_version is None:
                continue
            key = f"{game}-{loader}"
            java = 17 if game == "1.20.1" else 25 if game.startswith("26.") else 21
            build = config["builds"].get(key, {"portable": True}) | {"loader_version": loader_version}
            yield {"id": key, "minecraft": game, "loader": loader, "java": java, "build": build,
                   "artifact_id": artifact_ids.get(key, key)}


def modrinth_files(slug):
    for version in get_json(f"https://api.modrinth.com/v2/project/{quote(slug)}/version"):
        for file in version["files"]:
            if not file["filename"].endswith(".jar") or not file["primary"]:
                continue
            yield {
                "id": "mr:" + version["id"],
                "project": "mr:" + version["project_id"],
                "source": slug,
                "version": version["version_number"],
                "channel": version["version_type"],
                "date": version["date_published"],
                "games": version["game_versions"],
                "loaders": version["loaders"],
                "url": file["url"],
                "sha1": file["hashes"].get("sha1"),
                "filename": file["filename"],
                "size": file.get("size"),
                "downloads": version.get("downloads"),
                "requires": [
                    ("mr:" + dep["project_id"] if dep["project_id"] else None,
                     "mr:" + dep["version_id"] if dep["version_id"] else None)
                    for dep in version["dependencies"] if dep["dependency_type"] == "required"
                    and (dep["version_id"] or dep["project_id"])
                ],
            }


def curseforge_version(file, games):
    name = file["fileName"].removesuffix(".jar")
    for game in sorted(games, key=len, reverse=True):
        name = re.sub(rf"(?<![\d.])(?:mc)?{re.escape(game)}(?![\d.])", "", name)
    if match := re.search(r"(?<![\d.])v?(\d+(?:\.\d+)+(?:-[a-zA-Z0-9.]+)?)", name):
        return match.group(1).removesuffix("-all")
    return file["displayName"]


def curseforge_files(project, key, games):
    position = 0
    while True:
        if key:
            query = urlencode({"index": position, "pageSize": 50})
            body = get_json(f"https://api.curseforge.com/v1/mods/{project}/files?{query}", {"x-api-key": key})
        else:
            query = urlencode({"pageIndex": position, "pageSize": 50})
            body = get_json(f"https://www.curseforge.com/api/v1/mods/{project}/files?{query}")
        for file in body["data"]:
            game_versions = [value for value in file["gameVersions"] if value in games]
            loaders = [value.lower() for value in file["gameVersions"] if value.lower() in LOADERS]
            if (not file["fileName"].endswith(".jar") or not game_versions or not loaders
                    or file.get("isCompatibleWithClient") is False):
                continue
            public_download = f"https://www.curseforge.com/api/v1/mods/{project}/files/{file['id']}/download"
            yield {
                "id": f"cf:{file['id']}",
                "project": f"cf:{project}",
                "source": f"CurseForge {project}",
                "version": curseforge_version(file, game_versions),
                "channel": {1: "release", 2: "beta", 3: "alpha"}.get(file["releaseType"], "alpha"),
                "date": file.get("fileDate") or file["dateCreated"],
                "games": game_versions,
                "loaders": loaders,
                "url": file.get("downloadUrl") if key else public_download,
                "sha1": next((entry["value"] for entry in file.get("hashes", []) if entry["algo"] == 1), None),
                "filename": file["fileName"],
                "size": file.get("fileLength"),
                "downloads": file.get("totalDownloads", file.get("downloadCount")),
                "requires": [(f"cf:{dep['modId']}", None) for dep in file.get("dependencies", [])
                             if dep["relationType"] == 3],
            }
        page = body["pagination"]
        position += len(body["data"]) if key else 1
        covered = position if key else position * page["pageSize"]
        if not body["data"] or covered >= page["totalCount"]:
            break


def github_files(repo, games):
    # This port encodes its target loader and exact Minecraft interval in each asset name.
    versions = {game: tuple(map(int, game.split("."))) for game in games}
    token = os.environ.get("GITHUB_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else None
    page = 1
    while releases := get_json(f"https://api.github.com/repos/{repo}/releases?per_page=100&page={page}", headers):
        for release in releases:
            for asset in release["assets"]:
                match = PORT_ASSET.fullmatch(asset["name"])
                if not match:
                    continue
                loader, first, last = match.groups()
                low = tuple(map(int, first.split(".")))
                high = tuple(map(int, (last or first).split(".")))
                supported = [game for game, version in versions.items() if low <= version <= high]
                if not supported:
                    continue
                yield {
                    "id": f"gh:{asset['id']}",
                    "project": f"gh:{repo}",
                    "source": repo,
                    "version": release["tag_name"],
                    "channel": "beta" if release["prerelease"] else "release",
                    "date": release["published_at"],
                    "games": supported,
                    "loaders": [loader],
                    "url": asset["browser_download_url"],
                    "sha256": (asset.get("digest") or "").removeprefix("sha256:") or None,
                    "filename": asset["name"],
                    "size": asset.get("size"),
                    "downloads": asset.get("download_count"),
                    "requires": [],
                }
        if len(releases) < 100:
            break
        page += 1


def discover(config):
    key = os.environ.get("CURSEFORGE_API_KEY")
    games = config["minecraft"]
    files, issues = [], {}
    for mod, entry in config["mods"].items():
        for pinned in entry.get("pinned_files", []):
            project = f"pinned:{mod}"
            files.append(pinned | {"id": f"{project}:{pinned['sha256']}", "project": project,
                                   "source": entry["name"], "mod": mod, "channel": "release",
                                   "date": "", "requires": [], "aliases": []})
        sources = [(slug, modrinth_files, (slug,)) for slug in entry.get("modrinth", [])]
        sources.extend((repo, github_files, (repo, games)) for repo in entry.get("github", []))
        sources.extend((f"CurseForge {project}", curseforge_files, (project, key, games))
                       for project in entry.get("curseforge", []))
        seen = {}
        for name, fetch, arguments in sources:
            try:
                for file in fetch(*arguments):
                    game_versions = sorted(set(file["games"]) & set(games), key=games.index)
                    loaders = sorted(set(file["loaders"]) & set(LOADERS))
                    if not game_versions or not loaders:
                        continue
                    identity = (file.get("sha1") or file["id"], tuple(game_versions), tuple(loaders))
                    if previous := seen.get(identity):
                        previous["aliases"].append((file["project"], file["id"]))
                        if file.get("downloads") is not None:
                            previous["downloads"] = (previous.get("downloads") or 0) + file["downloads"]
                        continue
                    released = file | {"mod": mod, "games": game_versions, "loaders": loaders, "aliases": []}
                    seen[identity] = released
                    files.append(released)
            except (OSError, ValueError, KeyError) as error:
                issues.setdefault(mod, []).append(f"{name}: {error}")
    return files, issues


def case_id(target, physics, weapon, dependency_ids, runtime, *, probe=None):
    inputs = [target, physics, weapon, dependency_ids, runtime]
    if probe:
        inputs.append({"physics_probe": probe})
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:20]


def select_dependencies(latest, exact, primary, baselines, pins):
    chosen = {}
    runtime = set()
    missing = set()
    requests = [tuple(dependency) for file in primary for dependency in file["requires"]]
    # Exact requirements take precedence over a project's default release.
    requests.sort(key=lambda dependency: dependency[1] is None)
    seen = set()
    for project, release_id in requests:
        if (project, release_id) in seen:
            continue
        seen.add((project, release_id))
        if project in pins and not release_id:
            runtime.add(pins[project])
            continue
        if release_id:
            match = exact.get(release_id)
        else:
            match = next((file for file in latest if any(
                project == candidate for candidate, _ in [(file["project"], file["id"]), *file.get("aliases", [])]
            )), None)
        if match:
            current = chosen.setdefault(match["mod"], match["id"])
            if release_id and current != match["id"]:
                missing.add(f"conflicting dependency {release_id}")
            requests.extend(tuple(dependency) for dependency in match["requires"])
        else:
            missing.add(release_id or project)
    for name in baselines:
        if name in chosen:
            continue
        match = next((file for file in latest if file["mod"] == name), None)
        if match:
            chosen[name] = match["id"]
        else:
            missing.add(name)
    return sorted(chosen.values()), sorted(runtime), sorted(missing)


def shortlist(files, limit):
    by_mod = {}
    for file in files:
        # The public CurseForge catalog has no hashes. Group mirrors for ranking by
        # filename and size, while still running and recording one concrete artifact.
        key = ((file["filename"].casefold(), file["size"])
               if file.get("filename") and file.get("size") else (file["id"],))
        by_mod.setdefault(file["mod"], {}).setdefault(key, []).append(file)

    def published(file):
        return file["channel"] == "release", file["date"], file["id"]

    selected = {}
    for groups in by_mod.values():
        candidates = []
        for copies in groups.values():
            newest = max(copies, key=published)
            representative = max(copies, key=lambda file: (file["channel"] == "release",
                                                            file["id"].startswith("mr:"), file["date"], file["id"]))
            counts = [file["downloads"] for file in copies if file.get("downloads") is not None]
            candidates.append((representative, sum(counts) if counts else None, published(newest)))
        newest, downloads, _ = max(candidates, key=lambda entry: entry[2])
        selected[newest["id"]] = {"downloads": downloads, "reasons": ["latest"]}

        ranked = sorted(candidates, key=lambda entry: (entry[1] or 0, entry[2]), reverse=True)
        popular_versions = set()
        for file, downloads, _ in ranked:
            if len(popular_versions) >= limit or not downloads:
                break
            if file["version"] in popular_versions:
                continue
            popular_versions.add(file["version"])
            selected.setdefault(file["id"], {"downloads": downloads, "reasons": []})["reasons"].append("popular")
    return selected


def physics_endpoints(physics, target, config):
    declared = {}
    if target["loader"] == "forge":
        source = CONFIG.parents[2] / "src/main/resources/META-INF/mods.toml"
        declared = physics_floors(source.read_text(encoding="utf-8-sig"))
    configured = config.get("physics_minimums", {}).get(target["minecraft"], {})
    for latest_id in shortlist(physics, 0):
        file = next(row for row in physics if row["id"] == latest_id)
        family = file["mod"]
        siblings = [row for row in physics if row["mod"] == family]
        stable = [row for row in siblings if row["channel"] == "release"] or siblings
        ordered = {}
        for row in stable:
            if parsed := numeric_version(row["version"]):
                ordered.setdefault(parsed, row)
        if not ordered:
            raise ValueError(f"{target['id']}: cannot order {family} releases")
        floor = declared.get(family) or configured.get(family)
        minimum = numeric_version(floor) if floor else min(ordered)
        if minimum not in ordered:
            raise ValueError(f"{target['id']}: minimum {family} {floor} unavailable")
        below = [version for version in ordered if version < minimum]
        first = file if numeric_version(file["version"]) == minimum else ordered[minimum]
        yield family, first, file, ordered[max(below)] if below else None, declared.get(family)


def case_shards(cases, shards):
    if not any(case.get("physics_family") for case in cases):
        return [cases[index::shards] for index in range(shards)]
    families = {}
    for case in cases:
        families.setdefault(case["physics_family"], []).append(case)
    buckets = [[] for _ in range(shards)]
    for index, family in enumerate(families.values()):
        buckets[index % shards].extend(family)
    return buckets


def make_plan(config, files, issues, *, suite="full", only=""):
    all_targets = list(targets(config))
    build_targets = [target for target in all_targets if not only or target["id"] == only]
    if not build_targets:
        raise ValueError(f"Unknown target {only}")
    artifacts = {}
    for target in all_targets:
        artifacts.setdefault(target["artifact_id"], []).append(target)
    chosen_artifacts = {target["artifact_id"] for target in build_targets}
    test_targets = []
    cases = []
    selection = {}
    physics_checks = {}
    roles = {mod: details["role"] for mod, details in config["mods"].items()}
    for target in build_targets:
        game, loader, target_id = target["minecraft"], target["loader"], target["id"]
        eligible = [file for file in files if loader in file["loaders"] and game in file["games"]]
        latest = sorted(eligible, key=lambda file: (file["channel"] == "release",
                                                    file["id"].startswith("mr:"),
                                                    file["date"]), reverse=True)
        weapons = [file for file in latest if roles[file["mod"]] == "weapon"]
        physics = [file for file in latest if roles[file["mod"]] == "physics"]
        if suite != "smoke" and not physics:
            continue
        test_targets.append(target_id)
        if suite != "smoke" and not weapons:
            continue
        dependency_files = [file for file in latest if roles[file["mod"]] == "dependency"]
        preferred = config.get("preferred_dependencies", {}).get(target_id, [])
        dependency_files.sort(key=lambda file: file["id"] not in preferred)
        exact = {}
        for file in files:
            if roles[file["mod"]] == "dependency" and loader in file["loaders"]:
                exact[file["id"]] = file
                for _, release_id in file.get("aliases", []):
                    exact[release_id] = file
        by_id = {file["id"]: file for file in eligible}
        runtime = config.get("runtime", {}).get(target_id, {})
        default_dependencies = config.get("baseline_dependencies", {}).get(target_id, {})
        pins = config.get("legacy_pins", {}).get(target_id, {})
        def make_case(physical, weapon, covers, **options):
            weapon_mod = by_id[weapon]["mod"]
            names = ["creativecore", *default_dependencies.get("common", []),
                     *default_dependencies.get(weapon_mod, [])]
            if loader == "fabric":
                names.append("fabric-api")
            primary = [by_id[weapon], by_id[physical]]
            base_ids, resolved, missing = select_dependencies(dependency_files, exact, primary, names, pins)
            pinned = sorted(set(runtime.get("common", []) + runtime.get(weapon_mod, []) + resolved))
            return {
                "id": case_id(target_id, physical, weapon, base_ids, pinned, probe=options.get("physics_probe")),
                "target": target_id, "physics": physical, "weapon": weapon,
                "dependencies": base_ids, "runtime": pinned, "missing_dependencies": missing,
                "covers": sorted(covers),
                "namespace": config["mods"][weapon_mod]["namespace"],
                "loot": config["mods"][weapon_mod].get("loot", False),
            } | options

        pinned = config["smoke"][target_id]
        reference = pinned["weapon"]
        if suite == "smoke":
            missing = {reference} - {row["id"] for row in weapons}
            missing.update(set(pinned["physics"]) - {row["id"] for row in physics})
            if missing:
                raise ValueError(f"{target_id}: smoke releases unavailable: {', '.join(sorted(missing))}")
            cases.extend(make_case(physical, reference, {reference}) for physical in pinned["physics"])
            continue

        chosen = shortlist(weapons, config["popular_per_mod"]) if suite == "full" else {}
        if chosen:
            selection[target_id] = chosen
        if reference not in by_id:
            reference = next(iter(chosen or shortlist(weapons, 0)))
        checks = {}
        for family, minimum, newest, previous, declared in physics_endpoints(physics, target, config):
            floor_case = make_case(minimum["id"], reference, (), physics_family=family)
            expected_metadata = {"family": family, "minimum": declared}
            floor_case["expected_physics_floor"] = expected_metadata
            latest_case = floor_case if newest["id"] == minimum["id"] else make_case(
                newest["id"], reference, (), physics_family=family, requires_pass=[floor_case["id"]])
            if reference in chosen:
                latest_case["covers"] = [reference]
            cases.append(floor_case)
            if latest_case is not floor_case:
                cases.append(latest_case)
            checks[family] = {"minimum": floor_case["id"], "latest": latest_case["id"], "declared": declared}
            if previous:
                probe = make_case(previous["id"], reference, (), physics_family=family,
                                  physics_probe=family if declared else None)
                cases.append(probe)
                checks[family]["previous"] = probe["id"]
            prerequisites = list(dict.fromkeys([floor_case["id"], latest_case["id"]]))
            cases.extend(make_case(newest["id"], weapon, {weapon}, physics_family=family,
                                   requires_pass=prerequisites) for weapon in chosen if weapon != reference)
        physics_checks[target_id] = checks
    return {"targets": build_targets, "test_targets": test_targets, "files": files, "issues": issues, "cases": cases,
            "artifacts": {key: members for key, members in artifacts.items() if key in chosen_artifacts}, "suite": suite,
            **({"selection": selection, "popular_per_mod": config["popular_per_mod"]} if suite == "full" else {}),
            **({"physics_checks": physics_checks} if suite != "smoke" else {}),
            "mods": {key: value for key, value in config["mods"].items() if value["role"] != "dependency"},
            "minecraft": config["minecraft"]}
