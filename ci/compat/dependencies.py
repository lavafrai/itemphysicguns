"""Reconcile catalog dependencies with the manifests the client actually loads."""

import io
import json
import re
import tomllib
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from zipfile import BadZipFile, ZipFile


BUILTINS = {"minecraft", "java", "fabricloader", "forge", "neoforge"}
PROJECTS = {
    "fabric": "fabric-api",
    "forgeconfigapiport": "forge-config-api-port",
    "kotlinforforge": "kotlin-for-forge",
    "cloth_config": "cloth-config",
    "cardinal-components": "cardinal-components-api",
}


@dataclass(frozen=True)
class Requirement:
    owner: str
    mod: str
    ranges: tuple[str, ...]


class DependencyError(ValueError):
    """The client cannot be tested with the available dependency set."""


def manifests(jar, loader):
    provided = defaultdict(set)
    required = []
    names = set(jar.namelist())
    toml_name = "META-INF/neoforge.mods.toml" if loader == "neoforge" else "META-INF/mods.toml"
    if loader == "fabric" and "fabric.mod.json" in names:
        meta = json.loads(jar.read("fabric.mod.json"))
        if meta.get("environment") == "server":
            return provided, required, set()
        owner = meta["id"]
        for mod in (owner, *meta.get("provides", [])):
            provided[mod].add(meta["version"])
        required.extend(Requirement(owner, mod, (ranges,) if isinstance(ranges, str) else tuple(ranges))
                        for mod, ranges in meta.get("depends", {}).items())
        nested = [entry["file"] for entry in meta.get("jars", [])]
    elif loader != "fabric":
        if toml_name in names:
            meta = tomllib.loads(jar.read(toml_name).decode("utf-8-sig"))
            implementation = ""
            if "META-INF/MANIFEST.MF" in names:
                manifest = jar.read("META-INF/MANIFEST.MF").decode("utf-8", errors="replace")
                manifest = re.sub(r"\r?\n ", "", manifest)
                version = re.search(r"^Implementation-Version: (.*)$", manifest, re.M | re.I)
                implementation = version[1].strip() if version else ""
            for entry in meta.get("mods", []):
                supplied = entry.get("version", "")
                provided[entry["modId"]].add(implementation if supplied == "${file.jarVersion}" else supplied)
            if meta.get("modLoader") == "kotlinforforge":
                required.extend(Requirement(owner, "kotlinforforge", (meta.get("loaderVersion", ""),))
                                for owner in provided)
            for owner, entries in meta.get("dependencies", {}).items():
                for entry in entries:
                    if (entry.get("type", "required") == "required" and entry.get("mandatory", True)
                            and entry.get("side", "BOTH").upper() != "SERVER"):
                        required.append(Requirement(owner, entry["modId"], (entry.get("versionRange", ""),)))
        nested = []
        if "META-INF/jarjar/metadata.json" in names:
            nested = [entry["path"] for entry in json.loads(jar.read("META-INF/jarjar/metadata.json"))["jars"]]
    else:
        nested = []
    root_ids = set(provided)
    for path in nested:
        if path not in names:
            continue
        with ZipFile(io.BytesIO(jar.read(path))) as child:
            child_provided, child_required, _ = manifests(child, loader)
        for mod, versions in child_provided.items():
            provided[mod].update(versions)
        required.extend(child_required)
    return provided, required, root_ids


@lru_cache(maxsize=256)
def inspect(path, loader):
    with ZipFile(path) as jar:
        return manifests(jar, loader)


def physics_floors(source):
    dependencies = tomllib.loads(source).get("dependencies", {})
    entries = dependencies.get("itemphysicguns", dependencies.get("${mod_id}", []))
    return {entry["modId"]: match[1] for entry in entries
            if entry["modId"] in {"itemphysic", "itemphysiclite"}
            and (match := re.fullmatch(r"\[([^,\]]+),\)", entry.get("versionRange", "")))}


def numeric_version(version, *, maven=False):
    match = re.fullmatch(r"(\d+(?:\.\d+)*)(?:-([\w.-]+))?(?:\+[^\s]+)?", version)
    if not match:
        return None
    numbers = tuple(map(int, match[1].split(".")))
    size = len(numbers)
    while size > 1 and not numbers[size - 1]:
        size -= 1
    prerelease = tuple((0, int(part)) if part.isdigit() else (1, part)
                       for part in (match[2] or "").split("."))
    order = 0 if match[2] else 1
    if maven and re.match(r"(?:forge|neoforge|fabric)(?:[-.]|$)", match[2] or "", re.I):
        # Maven sorts these platform qualifiers after the plain release.
        order = 2
    return numbers[:size], order, prerelease


def fabric_term(version, term):
    if term == "*":
        return True
    operator, expected = re.fullmatch(r"(>=|<=|>|<|=|~|\^)?(.+)", term).groups()
    wildcard = re.fullmatch(r"(\d+(?:\.\d+)*)\.[xX*](?:\.[xX*])*", expected)
    actual = numeric_version(version)
    if wildcard and actual:
        prefix = tuple(map(int, wildcard[1].split(".")))
        return (actual[0] + (0,) * len(prefix))[:len(prefix)] == prefix
    wanted = numeric_version(expected)
    if actual is None or wanted is None:
        return version == expected if operator in (None, "=") else None
    if operator == ">=":
        return actual >= wanted
    if operator == "<=":
        return actual <= wanted
    if operator == ">":
        return actual > wanted
    if operator == "<":
        return actual < wanted
    # Fabric's caret and tilde are same-major and same-major/minor respectively.
    if operator in ("^", "~"):
        size = 1 if operator == "^" else 2
        return actual >= wanted and (actual[0] + (0, 0))[:size] == (wanted[0] + (0, 0))[:size]
    return actual == wanted


def range_matches(version, spec, loader):
    spec = spec.strip()
    if not spec or spec == "*":
        return True
    if loader == "fabric":
        terms = [fabric_term(version, term) for term in spec.split()]
        return False if False in terms else None if None in terms else True
    if spec[0] not in "[(":
        return True  # A bare Maven version is a recommendation rather than a hard interval.
    actual = numeric_version(version, maven=True)
    intervals = re.findall(r"(\[|\()([^\[\]()]*)(\]|\))", spec)
    if actual is None or not intervals:
        return None
    outcomes = []
    for start, bounds, end in intervals:
        if "," not in bounds:
            exact = numeric_version(bounds, maven=True)
            outcomes.append(actual == exact if exact else None)
            continue
        low, high = map(str.strip, bounds.split(",", 1))
        lower = numeric_version(low, maven=True) if low else None
        upper = numeric_version(high, maven=True) if high else None
        if (low and not lower) or (high and not upper):
            outcomes.append(None)
            continue
        outcomes.append((not lower or actual > lower or (start == "[" and actual == lower))
                        and (not upper or actual < upper or (end == "]" and actual == upper)))
    return True if True in outcomes else None if None in outcomes else False


def usable(versions, requirements, loader):
    return any(all(any(range_matches(version, spec, loader) is not False for spec in req.ranges)
                   for req in requirements) for version in versions)


def dependency_catalog(files, target, config):
    grouped = defaultdict(list)
    priority = config.get("preferred_dependencies", {}).get(target["id"], [])
    for release in files:
        if (config["mods"].get(release["mod"], {}).get("role") == "dependency" and release.get("url")
                and target["minecraft"] in release["games"] and target["loader"] in release["loaders"]):
            grouped[release["mod"]].append(release)
    for releases in grouped.values():
        releases.sort(key=lambda release: (release["id"] in priority, release["channel"] == "release",
                                           release["id"].startswith("mr:"), release["date"]), reverse=True)
    return grouped


def resolve(fixed, selected, catalog, loader, fetch):
    seen = set()

    def choose(libraries):
        state = tuple(sorted(libraries.items()))
        if state in seen:
            raise DependencyError("Несовместимые требования к версиям библиотек.")
        seen.add(state)
        provides = defaultdict(set)
        needs = defaultdict(list)
        for path in dict.fromkeys([*fixed, *libraries.values()]):
            found, requires, _ = inspect(path, loader)
            for mod, versions in found.items():
                provides[mod].update(versions)
            for req in requires:
                if req.mod not in BUILTINS:
                    needs[req.mod].append(req)
        unmet = next(((mod, reqs) for mod, reqs in needs.items()
                      if not usable(provides[mod], reqs, loader)), None)
        if unmet is None:
            return libraries, {}
        mod, requirements = unmet
        project = PROJECTS.get(mod, mod)
        if project not in catalog and mod.startswith("fabric-") and mod != "fabric-language-kotlin":
            project = "fabric-api"
        if project not in catalog and mod.startswith("cardinal-components-"):
            project = "cardinal-components-api"
        description = ", ".join(f"{req.owner} → {mod} ({' или '.join(req.ranges) or '*'})"
                                for req in dict.fromkeys(requirements))
        if any(mod in inspect(path, loader)[2] for path in fixed):
            raise DependencyError(f"Фиксированный JAR не удовлетворяет требованиям: {description}")
        candidates = catalog.get(project, [])
        # Inspect actual JAR versions, with plausible catalog matches first.
        candidates = sorted(candidates, key=lambda release:
                            usable({release["version"]}, requirements, loader), reverse=True)
        errors = []
        for release in candidates:
            try:
                path = fetch(release)
                if path == libraries.get(project):
                    continue
                versions = inspect(path, loader)[0].get(mod, set())
                version = next((value for value in sorted(versions) if usable({value}, requirements, loader)), None)
                if version is None:
                    continue
                resolved, changes = choose(libraries | {project: path})
            except (OSError, ValueError, KeyError, BadZipFile) as error:
                errors.append(f"{release['id']}: {error}")
                continue
            changes.setdefault(project, {"id": release["id"], "mod_id": mod, "version": version})
            return resolved, changes
        suffix = f" ({errors[0]})" if errors else ""
        raise DependencyError(f"Не найден подходящий JAR для {description}{suffix}")

    resolved, changes = choose(selected)
    selected.update(resolved)
    return changes
