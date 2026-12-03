"""Command line entry point for the compatibility workflow."""

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

from catalog import CONFIG, case_shards, discover, make_plan, read_json, write_json
from report import collect, render

ROOT = CONFIG.parents[2]


def runtime_matrix(plan, only):
    return [{"target": target["id"], "artifact_id": target.get("artifact_id", target["id"]),
             "java": target["java"], "loader_version": target["build"]["loader_version"],
             "portable": bool(target["build"].get("portable")),
             "gradle_version": target["build"].get("gradle_version", "")}
            for target in plan["targets"] if target["build"] and (not only or target["id"] == only)]


def build_matrix(plan, only):
    builds = {}
    for entry in runtime_matrix(plan, only):
        builds.setdefault(entry["artifact_id"], entry)
    return {"include": list(builds.values())}


def test_matrix(plan, only, chunk_size):
    entries = runtime_matrix(plan, only)
    counts = Counter(case["target"] for case in plan["cases"])
    sizes = [counts[entry["target"]] for entry in entries]
    chunk_size = max(chunk_size, math.ceil(sum(sizes) / 256))
    while sum(math.ceil(size / chunk_size) for size in sizes) > 256:
        chunk_size += 1
    include = []
    for entry, count in zip(entries, sizes):
        shards = math.ceil(count / chunk_size)
        if shards and plan.get("physics_checks"):
            cases = [case for case in plan["cases"] if case["target"] == entry["target"]]
            shards = len([bucket for bucket in case_shards(cases, shards) if bucket])
        include.extend(entry | {"shard": index, "shards": shards, "cache_profile": shards >= 3}
                       for index in range(shards))
    return {"include": include}


def build(plan, target_id, destination, gradle=None, libraries=None):
    target = next(item for item in plan["targets"] if item["id"] == target_id)
    recipe = target["build"]
    if not recipe:
        raise ValueError(f"No build recipe for {target_id}")
    if recipe.get("portable"):
        from portable import build_port
        members = plan.get("artifacts", {}).get(target.get("artifact_id"), ())
        build_port(target, destination, libraries=libraries, variants=members if len(members) > 1 else ())
        return
    workdir = ROOT / recipe.get("directory", ".")
    if gradle or recipe.get("gradle_version"):
        executable = shutil.which(gradle or "gradle")
        if not executable:
            raise ValueError(f"Gradle not found for {target_id}; set --gradle to its executable")
        launcher = [executable]
        if os.name == "nt" and Path(executable).suffix.lower() in {".bat", ".cmd"}:
            launcher = ["cmd.exe", "/d", "/c", executable]
    else:
        launcher = ["cmd.exe", "/d", "/c", "gradlew.bat"] if os.name == "nt" else ["bash", "./gradlew"]
    command = [*launcher, "--no-daemon", *recipe["gradle"]]
    subprocess.run(command, cwd=workdir, check=True)
    jars = [path for path in workdir.glob(recipe["artifact"]) if not
            path.name.endswith(("-sources.jar", "-dev.jar", "-javadoc.jar"))]
    if len(jars) != 1:
        raise ValueError(f"Expected one production JAR for {target_id}, got {jars}; use a clean build directory")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(jars[0], destination)


def failed_physics_check(plan, results):
    def status(case_id):
        return results.get(case_id, {}).get("status")

    return any(status(check["minimum"]) != "pass" or status(check["latest"]) != "pass"
               or status(check.get("previous")) == "pass"
               for families in plan.get("physics_checks", {}).values() for check in families.values())


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan")
    plan.add_argument("--out", type=Path, required=True)
    plan.add_argument("--only", default="")
    plan.add_argument("--suite", choices=("smoke", "physics", "full"), default="full")
    plan.add_argument("--chunk-size", type=int, default=30)
    compile_cmd = commands.add_parser("build")
    compile_cmd.add_argument("--plan", type=Path, required=True)
    compile_cmd.add_argument("--target", required=True)
    compile_cmd.add_argument("--out", type=Path, required=True)
    compile_cmd.add_argument("--gradle", help="Path to the Gradle executable")
    compile_cmd.add_argument("--libraries", type=Path, help="Pre-fetched libraries for a portable build.")
    libraries = commands.add_parser("build-libraries")
    libraries.add_argument("--out", type=Path, required=True)
    prepare = commands.add_parser("prepare")
    prepare.add_argument("--plan", type=Path, required=True)
    prepare.add_argument("--target", required=True)
    prepare.add_argument("--cache", type=Path, required=True)
    prepare.add_argument("--java", help="Path to Java. Defaults to JAVA_HOME or PATH.")
    test = commands.add_parser("test")
    test.add_argument("--plan", type=Path, required=True)
    test.add_argument("--target", required=True)
    test.add_argument("--jar", type=Path, required=True)
    test.add_argument("--out", type=Path, required=True)
    test.add_argument("--cache", type=Path, required=True)
    test.add_argument("--java", help="Path to Java. Defaults to JAVA_HOME or PATH.")
    test.add_argument("--timeout", type=int, default=240)
    test.add_argument("--shard", type=int, default=0)
    test.add_argument("--shards", type=int, default=1)
    test.add_argument("--case", help="Run only the given case ID")
    test.add_argument("--require-complete", action="store_true", help="Fail if a runner error prevented a client test.")
    report = commands.add_parser("report")
    report.add_argument("--plan", type=Path, required=True)
    report.add_argument("--results", type=Path, required=True)
    report.add_argument("--out", type=Path, required=True)
    report.add_argument("--require-complete", action="store_true", help="Fail after writing the report if tests are missing.")
    arguments = parser.parse_args()
    if arguments.command == "plan":
        if arguments.chunk_size < 1:
            parser.error("--chunk-size must be positive")
        config = read_json(CONFIG)
        files, issues = discover(config)
        try:
            data = make_plan(config, files, issues, suite=arguments.suite, only=arguments.only)
        except ValueError as error:
            parser.error(str(error))
        write_json(arguments.out, data)
        build_jobs = build_matrix(data, arguments.only)
        smoke_jobs = test_matrix(data, arguments.only, arguments.chunk_size)
        shared_profiles = {entry["target"] for entry in smoke_jobs["include"] if entry["cache_profile"]}
        profile_jobs = {"include": [entry for entry in runtime_matrix(data, arguments.only)
                                    if entry["target"] in shared_profiles]}
        print(f"{arguments.suite}: {len(build_jobs['include'])} JARs, {len(data['test_targets'])} client targets, "
              f"{len(files)} published files, {len(data['cases'])} planned tests")
        if output_file := os.environ.get("GITHUB_OUTPUT"):
            with open(output_file, "a", encoding="utf-8") as output:
                needs_libraries = any(entry["portable"] for entry in build_jobs["include"])
                print(f"has_portable_builds={str(needs_libraries).lower()}", file=output)
                for key, matrix in (("builds", build_jobs), ("tests", smoke_jobs), ("profiles", profile_jobs)):
                    print(f"{key}={json.dumps(matrix)}", file=output)
                    print(f"has_{key}={str(bool(matrix['include'])).lower()}", file=output)
        return
    if arguments.command == "build-libraries":
        from portable import compile_libraries
        jars = compile_libraries(arguments.out)
        print(f"Verified {len(jars)} compile libraries in {arguments.out}")
        return
    data = read_json(arguments.plan)
    if arguments.command == "build":
        build(data, arguments.target, arguments.out, arguments.gradle, arguments.libraries)
    elif arguments.command == "prepare":
        from runner import java_executable, prepare_profile
        target = next(item for item in data["targets"] if item["id"] == arguments.target)
        prepare_profile(target, arguments.cache, java_executable(arguments.java))
    elif arguments.command == "test":
        if not 0 <= arguments.shard < arguments.shards or arguments.timeout <= 0:
            parser.error("invalid shard or timeout")
        from runner import run
        counts = run(data, arguments.target, arguments.shard, arguments.shards, arguments.jar, arguments.out,
                     arguments.cache, arguments.java, arguments.timeout, arguments.case)
        if arguments.require_complete and counts["pending"]:
            raise SystemExit(f"{counts['pending']} profiles could not be tested. See the diagnostic artifacts.")
        if arguments.require_complete and data.get("suite") == "smoke" and counts["fail"]:
            raise SystemExit(f"{counts['fail']} smoke profiles failed. See the client logs.")
    else:
        results = collect(arguments.results)
        counts = render(data, results, read_json(CONFIG.with_name("visual-verifications.json")), arguments.out)
        coverage = (f"| Planned | Passed | Failed in client | Runner errors | Missing result |\n"
                    f"| ---: | ---: | ---: | ---: | ---: |\n"
                    f"| {len(data['cases'])} | {counts['pass']} | {counts['fail']} | "
                    f"{counts['pending']} | {counts['missing']} |\n")
        if summary_file := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(summary_file, "a", encoding="utf-8") as summary:
                issue_count = sum(map(len, data["issues"].values()))
                suite = data.get("suite", "full")
                summary.write(f"## Compatibility coverage ({suite})\n\n{coverage}\nCatalog errors: {issue_count}\n")
        print(coverage, end="")
        print(f"Report: {arguments.out}")
        smoke = data.get("suite") == "smoke"
        if arguments.require_complete and (counts["pending"] or counts["missing"] or (data["issues"] and not smoke)):
            raise SystemExit("Incomplete compatibility run. See the report and the diagnostic artifacts.")
        if arguments.require_complete and smoke and counts["fail"]:
            raise SystemExit("Smoke profiles failed. See the report and the client logs.")
        if arguments.require_complete and failed_physics_check(data, results):
            raise SystemExit("ItemPhysic compatibility boundaries do not match. See the report and the client logs.")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="backslashreplace")
    cli()
