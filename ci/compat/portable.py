"""Compile one of the portable client ports against an exact game ABI."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import IncompleteRead
from pathlib import Path
from random import uniform
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from catalog import HEADERS, read_json

ROOT = Path(__file__).resolve().parents[2]
PORT = ROOT / "ports" / "portable"
MOJANG_MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
PACKAGE = "ru.lavafrai.svogame.itemphysicguns.portable"
MIXIN_CONFIG = "itemphysicguns.portable.mixins.json"
MAVEN_CENTRAL = "https://repo.maven.apache.org/maven2/"
MAVEN_MIRROR = "https://maven-central.storage-download.googleapis.com/maven2/"
ARTIFACTS = {
    "asm.jar": (MAVEN_CENTRAL + "org/ow2/asm/asm/9.9.1/asm-9.9.1.jar",
                "6f3828a215c920059a5efa2fb55c233d6c54ec5cadca99ce1b1bdd10077c7ddd"),
    "asm-tree.jar": (MAVEN_CENTRAL + "org/ow2/asm/asm-tree/9.9.1/asm-tree-9.9.1.jar",
                     "0f3555096b720b820bbacab0b515589bee0200bee099bda14c561738ae837ba1"),
    "mixin.jar": ("https://maven.fabricmc.net/net/fabricmc/sponge-mixin/"
                  "0.17.5+mixin.0.8.7/sponge-mixin-0.17.5+mixin.0.8.7.jar",
                  "03f0065023bfc3045d71bfb99872451d9ad5a0800a5a0dac34ab8c7d5c134f5d"),
    "joml.jar": (MAVEN_CENTRAL + "org/joml/joml/1.10.8/joml-1.10.8.jar",
                 "bf19510145178df82cd3bd37edd514c13f411531ec5545299fd3abcbc98fe7c2"),
}
PRIMITIVES = {"void": "V", "boolean": "Z", "byte": "B", "char": "C", "short": "S",
              "int": "I", "float": "F", "long": "J", "double": "D"}
CLASS_DESCRIPTOR = re.compile(r"L([^;]+);")
METHOD = re.compile(r"(?:\d+:\d+:)?(\S+) (\S+)\(([^)]*)\)(?::.*)?$")
DOWNLOAD_ATTEMPTS = 5


@dataclass(frozen=True)
class Member:
    name: str
    inputs: tuple[str, ...]
    output: str
    runtime_name: str


def specifications():
    return [line.split() for line in (PORT / "bindings.txt").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")]


def retry_after(error):
    value = error.headers.get("Retry-After") if isinstance(error, HTTPError) and error.headers else None
    if not value:
        return 0
    value = value.strip()
    if value.isascii() and value.isdigit():
        return int(value)
    try:
        retry_at = parsedate_to_datetime(value)
    except (ValueError, TypeError, OverflowError):
        return 0
    if retry_at.tzinfo is None:
        retry_at = retry_at.replace(tzinfo=timezone.utc)
    return max(0, (retry_at - datetime.now(timezone.utc)).total_seconds())


def digest_matches(path, algorithm, expected):
    with path.open("rb") as file:
        return hashlib.file_digest(file, algorithm).hexdigest() == expected


def download(url, destination, sha1=None, *, sha256=None):
    if destination.exists() and (not sha256 or digest_matches(destination, "sha256", sha256)):
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as directory:
        path = Path(directory) / "download"
        for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
            try:
                with urlopen(Request(url, headers=HEADERS), timeout=90) as reply, path.open("wb") as file:
                    shutil.copyfileobj(reply, file)
                break
            except (OSError, IncompleteRead) as error:
                retryable = (not isinstance(error, HTTPError)
                             or error.code in {404, 408, 429} or 500 <= error.code < 600)
                if not retryable or attempt == DOWNLOAD_ATTEMPTS:
                    raise OSError(f"Download failed for {url}: {error}") from error
                delay = max(4 * 2 ** (attempt - 1) + uniform(0, 3), retry_after(error))
                print(f"{url}: {error}. Retrying in {delay:.1f}s "
                      f"(attempt {attempt + 1}/{DOWNLOAD_ATTEMPTS}).", flush=True)
                time.sleep(delay)
        if ((sha1 and not digest_matches(path, "sha1", sha1))
                or (sha256 and not digest_matches(path, "sha256", sha256))):
            raise ValueError(f"Checksum mismatch: {url}")
        path.replace(destination)
    return destination


def compile_libraries(directory, *, allow_download=True):
    jars = []
    for name, (source, checksum) in ARTIFACTS.items():
        jar = directory / name
        if not allow_download:
            if not jar.is_file() or not digest_matches(jar, "sha256", checksum):
                raise ValueError(f"Missing or invalid compile library in shared artifact: {jar}")
        else:
            mirror = source.replace(MAVEN_CENTRAL, MAVEN_MIRROR, 1)
            try:
                download(mirror, jar, sha256=checksum)
            except OSError:
                if mirror == source:
                    raise
                print(f"Maven mirror unavailable for {name}. Trying {source}.", flush=True)
                download(source, jar, sha256=checksum)
        jars.append(jar)
    return jars


def game_metadata(version, cache):
    path = cache / f"{version}.json"
    if not path.is_file():
        manifest = cache / "manifest.json"
        download(MOJANG_MANIFEST, manifest)
        version_url = next(entry["url"] for entry in read_json(manifest)["versions"] if entry["id"] == version)
        download(version_url, path)
    return read_json(path)


def descriptor(name, class_names):
    if name.endswith("[]"):
        return "[" + descriptor(name[:-2], class_names)
    return PRIMITIVES.get(name) or "L" + class_names.get(name, name).replace(".", "/") + ";"


def method_descriptor(record, names):
    inputs = "".join(descriptor(arg, names) for arg in record.inputs)
    return "(" + inputs + ")" + descriptor(record.output, names)


def proguard(path, owners):
    classes, fields, methods = {}, {}, {}
    owner = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if " -> " not in line or line.startswith("#"):
            continue
        member, runtime = line.strip().rsplit(" -> ", 1)
        if not line.startswith(" "):
            owner = member
            classes[owner] = runtime.rstrip(":")
        elif owner in owners:
            if match := METHOD.fullmatch(member):
                result, name, args = match.groups()
                inputs = tuple(args.split(",")) if args else ()
                methods.setdefault(owner, []).append(Member(name, inputs, result, runtime))
            else:
                _, name = member.rsplit(" ", 1)
                fields[owner, name] = runtime
    return classes, fields, methods


def intermediary(path):
    classes, fields, methods = {}, {}, {}
    owner = ""
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        values = line.lstrip("\t").split("\t")
        if values[0] == "c" and not line.startswith("\t"):
            _, owner, name = values
            classes[owner.replace("/", ".")] = name.replace("/", ".")
        elif values[0] in {"m", "f"}:
            kind, desc, official, mapped = values
            if kind == "m":
                methods[owner.replace("/", "."), official, desc] = mapped
            else:
                fields[owner.replace("/", "."), official] = mapped
    return classes, fields, methods


def decoded_type(desc):
    arrays = len(desc) - len(desc.lstrip("["))
    desc = desc.lstrip("[")
    if desc.startswith("L"):
        return desc[1:-1].replace("/", ".") + "[]" * arrays
    name = next(name for name, value in PRIMITIVES.items() if value == desc)
    return name + "[]" * arrays


def unobfuscated(jar, owners, javap):
    classes, fields, methods = {}, {}, {}
    result = subprocess.run([javap, "-classpath", str(jar), "-p", "-s", *sorted(owners)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    owner, previous = "", ""
    for line in result.stdout.splitlines():
        if not line.startswith(" "):
            if match := re.search(r" (?:class|interface|record) ([^ <{]+)", line):
                owner = match.group(1).rstrip(",")
                classes[owner] = owner
            previous = ""
            continue
        if not line.strip().startswith("descriptor:"):
            previous = line.strip()
            continue
        desc = line.strip().split()[1]
        if desc.startswith("("):
            args, returned = desc[1:].split(")")
            inputs = tuple(decoded_type(arg) for arg in re.findall(r"\[*?(?:L[^;]+;|[ZBCSIFJD])", args))
            method = previous.split("(")[0].split()[-1]
            name = "<init>" if method == owner else method
            methods.setdefault(owner, []).append(Member(name, inputs, decoded_type(returned), name))
        else:
            name = previous.rstrip(";").split()[-1]
            fields[owner, name] = name
    return classes, fields, methods


def select_method(methods, names, count, first_types):
    for types in first_types or (None,):
        for name in names:
            for arity in count:
                for method in methods:
                    if method.name == name and len(method.inputs) == arity and (types is None or method.inputs[0] == types):
                        return method
    return None


def bindings(version, loader, cache, javap):
    specs = specifications()
    owners = {name for row in specs for name in row[2].split(",")}
    game = game_metadata(version, cache)
    changed = "client_mappings" in game["downloads"]
    if changed:
        item = game["downloads"]["client_mappings"]
        mapping = download(item["url"], cache / f"{version}.txt", item["sha1"])
        classes, fields, methods = proguard(mapping, owners)
    else:
        item = game["downloads"]["client"]
        jar = download(item["url"], cache / f"{version}.jar", item["sha1"])
        classes, fields, methods = unobfuscated(jar, owners, javap)
    fabric = changed and loader == "fabric"
    if fabric:
        tiny = cache / f"{version}.tiny"
        if not tiny.is_file():
            path = download(f"https://maven.fabricmc.net/net/fabricmc/intermediary/{version}/intermediary-{version}-v2.jar",
                            cache / f"intermediary-{version}.jar")
            with ZipFile(path) as jar:
                tiny.write_bytes(jar.read("mappings/mappings.tiny"))
        mapped, field_map, method_map = intermediary(tiny)
        runtime = {name: mapped.get(value, value) for name, value in classes.items()}
    else:
        runtime = {name: name for name in classes}
    result = {}
    for kind, key, possible_owners, *arguments in specs:
        optional = arguments[-1:] == ["?"]
        if optional:
            arguments.pop()
        alternatives = possible_owners.split(",")
        for owner in alternatives:
            if owner not in classes:
                continue
            if kind == "c":
                result[key] = runtime[owner]
                break
            if kind == "f":
                name = arguments[0]
                if (owner, name) in fields:
                    official = fields[owner, name]
                    mapped_name = field_map.get((classes[owner], official), official) if fabric else name
                    result[key] = "|".join((runtime[owner], mapped_name))
                    break
                continue
            names, arities, *first = arguments
            member = select_method(methods.get(owner, ()), names.split(","), tuple(map(int, arities.split(","))),
                                   first[0].split(",") if first else ())
            if member:
                if fabric:
                    raw = method_descriptor(member, classes)
                    mapped_name = method_map.get((classes[owner], member.runtime_name, raw))
                    if mapped_name is None and len(alternatives) > 1 and member.name != "<init>":
                        continue
                    mapped_name = mapped_name or member.runtime_name
                else:
                    mapped_name = member.name
                result[key] = "|".join((runtime[owner], mapped_name, method_descriptor(member, runtime)))
                break
        else:
            if not optional:
                raise ValueError(f"Minecraft {version} {loader} has no binding for {key}")
    return result


def mixin_source(class_name, target):
    return f"""package {PACKAGE}.mixin;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Pseudo;
@Pseudo
@Mixin(targets = "{target}", remap = false)
class {class_name} {{}}
"""


def metadata(targets, mod_version, license_name):
    game, loader = targets["minecraft"], targets["loader"]
    if loader == "fabric":
        return "fabric.mod.json", json.dumps({
            "schemaVersion": 1, "id": "itemphysicguns", "version": mod_version, "name": "ItemPhysic Guns",
            "environment": "client", "mixins": [MIXIN_CONFIG], "license": license_name,
            "depends": {"fabricloader": ">=0.16.0", "minecraft": game, "java": f">={targets['java']}"},
        }, indent=2)
    return "META-INF/neoforge.mods.toml", f"""modLoader = "lowcodefml"
loaderVersion = "[1,)"
license = "{license_name}"
[[mods]]
modId = "itemphysicguns"
version = "{mod_version}"
displayName = "ItemPhysic Guns"
displayTest = "IGNORE_ALL_VERSION"
[[mixins]]
config = "{MIXIN_CONFIG}"
[[dependencies.itemphysicguns]]
modId = "minecraft"
type = "required"
versionRange = "[{game}]"
ordering = "NONE"
side = "BOTH"
"""


def build_port(target, destination, *, variants=(), cache=None, javac=None, libraries=None):
    cache = cache or ROOT / "build" / "compat-review" / "mappings"
    javac = javac or shutil.which("javac")
    if not javac:
        raise ValueError("A JDK with javac is required to build the portable ports")
    jars = compile_libraries(libraries if libraries is not None else cache, allow_download=libraries is None)
    javap = str(Path(javac).with_name("javap.exe" if Path(javac).suffix == ".exe" else "javap"))
    symbols = bindings(target["minecraft"], target["loader"], cache, javap)
    if variants:
        loaders = {variant["loader"] for variant in variants}
        if (loaders != {"fabric", "neoforge"} or len(variants) != 2 or target not in variants
                or any(variant["minecraft"] != target["minecraft"] or variant["java"] != target["java"]
                       or not variant["build"].get("portable") for variant in variants)):
            raise ValueError(f"{target['id']}: a shared JAR requires Fabric and NeoForge on the same Minecraft and Java versions")
        for variant in variants:
            if variant != target and bindings(variant["minecraft"], variant["loader"], cache, javap) != symbols:
                raise ValueError(f"{target['id']}: runtime bindings differ from {variant['id']}")
    mixins = {
        "Full": "team.creative.itemphysic.client.ItemPhysicClient",
        "Lite": "team.creative.itemphysiclite.ItemPhysicLite",
        "ClientTick": symbols["Game"],
        "VanillaDrop": symbols["DropRenderer"],
    }
    if "extract" in symbols:
        mixins["ExtractDrop"] = symbols["DropRenderer"]
    project = dict(line.split("=", 1) for line in (ROOT / "gradle.properties").read_text().splitlines()
                   if line.startswith(("mod_version=", "mod_license=")))
    with TemporaryDirectory() as work:
        directory = Path(work)
        output = directory / "classes"
        output.mkdir()
        generated = []
        for name, owner in mixins.items():
            file = directory / f"{name}.java"
            file.write_text(mixin_source(name, owner), encoding="utf-8")
            generated.append(file)
        subprocess.run([javac, "--release", "17", "-proc:none", "-encoding", "UTF-8", "-classpath",
                        os.pathsep.join(map(str, jars)), "-d", str(output),
                        *map(str, sorted((PORT / "src").glob("*.java"))), *map(str, generated)], check=True)
        data = {str(f.relative_to(output).as_posix()): f.read_bytes() for f in output.rglob("*.class")}
        for variant in variants or (target,):
            path, value = metadata(variant, project["mod_version"], project["mod_license"])
            data[path] = value.encode()
        data["META-INF/MANIFEST.MF"] = b"Manifest-Version: 1.0\r\n\r\n"
        data["ipg-game.properties"] = "".join(f"{key}={value}\n" for key, value in sorted(symbols.items())).encode()
        data[MIXIN_CONFIG] = json.dumps({
            "required": True, "minVersion": "0.8", "package": PACKAGE + ".mixin",
            "plugin": PACKAGE + ".RenderMixins", "compatibilityLevel": "JAVA_17", "client": list(mixins),
        }, indent=2).encode()
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=destination.parent) as staging:
            path = Path(staging) / destination.name
            with ZipFile(path, "w") as archive:
                for name, contents in sorted(data.items()):
                    archive.writestr(ZipInfo(name), contents, compress_type=ZIP_DEFLATED)
            path.replace(destination)
    print(f"Built {target['id']} at {destination}", flush=True)
