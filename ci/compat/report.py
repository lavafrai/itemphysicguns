"""Render planned weapon releases and their observed compatibility."""

import re
from collections import Counter, defaultdict
from html import escape
from pathlib import Path

from catalog import read_json

LABELS = {
    "absent": "Нет релиза",
    "fail": "Ошибка",
    "pass": "Запуск OK",
    "verified": "Визуально проверено",
    "pending": "Нет результата",
}
LOADERS = {"forge": "Forge", "neoforge": "NeoForge", "fabric": "Fabric"}
STYLES = """
:root {
  color-scheme: dark; font-family: system-ui, sans-serif;
  background: #111923; color: #eef3f8;
  --surface: #192432; --edge: #354458; --subtle: #b7c5d6; --square: 1.36rem;
}
body { max-width: 72rem; margin: 0 auto; padding: clamp(.85rem, 3vw, 2.4rem); }
[hidden] { display: none !important; }
h1 { margin: 0; font-size: clamp(1.45rem, 3vw, 2rem); }
p { color: var(--subtle); }
.run-summary { margin: .35rem 0 1.15rem; }
summary { cursor: pointer; font-weight: 650; padding: .65rem 0; }
nav, .legend { display: flex; flex-wrap: wrap; gap: .45rem .75rem; align-items: center; margin: .75rem 0; }
a { color: #b4d7ff; }
nav a { padding: .35rem .65rem; border: 1px solid var(--edge); border-radius: .4rem; text-decoration: none; }
nav a:hover { background: var(--surface); }
nav a[aria-current=true], .loader-options button[aria-pressed=true] {
  border-color: #7aa4ce; background: #24394e; color: #f2f7ff;
}
.legend { color: var(--subtle); font-size: .86rem; }
.legend > span { display: inline-flex; gap: .4rem; align-items: center; }
.swatch, .square {
  display: block; aspect-ratio: 1; padding: 0; border: 1px solid #ffffff25; border-radius: .2rem;
}
.swatch { inline-size: .8rem; }
.square { inline-size: var(--square); cursor: pointer; }
.square:hover, .square:focus-visible { outline: 2px solid #f3f6fb; outline-offset: 1px; }
.absent { background: #000; }
.pending { background: #566578; }
.fail { background: #fa6873; }
.pass { background: #f6cf54; }
.verified { background: #47cc85; }
.mod { border-top: 1px solid var(--edge); scroll-margin-top: 1rem; }
.mod > summary { font-size: 1.1rem; }
.loader-options { display: flex; flex-wrap: wrap; gap: .45rem; margin: .6rem 0; }
.loader-options button { cursor: pointer; }
.loader-matrix { box-sizing: border-box; width: fit-content; max-width: 100%; padding: 0 .75rem;
  margin: 0 0 .4rem; border: 1px solid var(--edge); border-radius: .5rem; }
.loader-matrix[open] { background: var(--surface); }
.loader-matrix summary { padding: .45rem 0; }
.interactive .mod:not([open]), .interactive .mod > summary,
.interactive .loader-matrix:not([open]), .interactive .loader-matrix > summary { display: none; }
.interactive .loader-matrix[open] { padding-block: .4rem; }
.matrix-scroll { overflow-x: auto; margin: 0 -.28rem; }
table { font-variant-numeric: tabular-nums; }
.matrix { border-spacing: .28rem .24rem; }
.matrix th { white-space: nowrap; text-align: start; font-size: .75rem; }
.matrix th:first-child { position: sticky; inset-inline-start: 0; z-index: 1; background: var(--surface); }
.matrix th:first-child { padding-inline-end: .6rem; }
.matrix thead th { vertical-align: bottom; color: var(--subtle); }
.matrix td { padding: 0; }
.version-label {
  display: inline-block; writing-mode: vertical-rl; transform: rotate(180deg);
  max-inline-size: 8.5rem; overflow: hidden; text-overflow: ellipsis; font-weight: 500;
}
.matrix-filters { display: flex; flex-wrap: wrap; align-items: center; gap: .55rem; margin: .15rem 0 .55rem; }
.matrix-filters select, .loader-options button, dialog button {
  padding: .4rem .55rem; border: 1px solid var(--edge); border-radius: .35rem;
  background: #202e40; color: #eef3f8; font: inherit;
}
.matrix-filters select { font-size: .83rem; }
.matrix-empty { margin: .65rem 0; font-size: .9rem; }
.coverage { margin-top: .6rem; border-top: 1px solid var(--edge); }
.coverage .scroll { overflow-x: auto; }
.coverage table { border-collapse: collapse; }
.coverage th, .coverage td { padding: .35rem .55rem; text-align: start; border-bottom: 1px solid var(--edge); }
dialog {
  box-sizing: border-box; width: min(32rem, calc(100vw - 2rem)); max-height: calc(100vh - 2rem);
  padding: 1.2rem; background: var(--surface); color: inherit; border: 1px solid var(--edge); border-radius: .6rem;
}
dialog::backdrop { background: #080d16b8; }
dialog h2 { margin: 0; font-size: 1.08rem; }
dialog p { white-space: pre-wrap; overflow-wrap: anywhere; }
dialog button { cursor: pointer; }
@media (max-width: 25rem) {
  :root { --square: 1.12rem; }
  .matrix { border-spacing: .2rem .24rem; }
  .loader-matrix { padding-inline: .5rem; }
}
"""
SCRIPT = """
function setupFilters(matrix) {
  const filters = matrix.querySelector(".matrix-filters");
  if (!filters) return;
  const table = matrix.querySelector(".matrix");
  const empty = matrix.querySelector(".matrix-empty");
  const headers = Array.from(table.tHead.rows[0].cells).slice(1);
  const rows = Array.from(table.tBodies[0].rows, (row) => ({
    row, cells: Array.from(row.cells).slice(1),
  }));
  function applyFilters() {
    const minecraft = filters.querySelector("[name=minecraft]")?.value;
    const status = filters.querySelector("[name=status]")?.value;
    const visibleColumns = new Set();
    for (const {row, cells} of rows) {
      const matchingGame = !minecraft || row.dataset.minecraft === minecraft;
      let hasMatch = false;
      cells.forEach((cell, index) => {
        const scheduled = cell.dataset.status;
        const match = matchingGame && scheduled && (!status || scheduled === status);
        if (match) {
          hasMatch = true;
          visibleColumns.add(index);
        }
        if (cell.firstElementChild) cell.firstElementChild.hidden = Boolean(status && !match);
      });
      row.hidden = !hasMatch;
    }
    headers.forEach((header, index) => { header.hidden = !visibleColumns.has(index); });
    for (const {cells} of rows) {
      cells.forEach((cell, index) => { cell.hidden = !visibleColumns.has(index); });
    }
    table.hidden = !visibleColumns.size;
    empty.hidden = Boolean(visibleColumns.size);
  }
  filters.addEventListener("change", applyFilters);
  filters.hidden = false;
  applyFilters();
}

for (const matrix of document.querySelectorAll(".loader-matrix")) setupFilters(matrix);
for (const options of document.querySelectorAll(".loader-options")) {
  const mod = options.closest(".mod");
  options.addEventListener("click", (event) => {
    const choice = event.target.closest("button");
    if (!choice) return;
    mod.querySelector('[data-loader="' + choice.dataset.choice + '"]').open = true;
    for (const button of options.children) {
      button.setAttribute("aria-pressed", String(button === choice));
    }
  });
  options.hidden = false;
}
document.documentElement.classList.add("interactive");

const links = Array.from(document.querySelectorAll("nav a"));
const defaultMod = document.querySelector(".mod[open]") || document.querySelector(".mod");
function openLinkedMod(hash) {
  const selected = document.getElementById(hash.slice(1));
  const mod = selected?.classList.contains("mod") ? selected : defaultMod;
  if (!mod) return;
  mod.open = true;
  for (const link of links) {
    if (link.hash === "#" + mod.id) link.setAttribute("aria-current", "true");
    else link.removeAttribute("aria-current");
  }
}
window.addEventListener("hashchange", () => openLinkedMod(window.location.hash));
document.querySelector("nav")?.addEventListener("click", (event) => {
  const link = event.target.closest("a");
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (window.location.hash !== link.hash) history.pushState(null, "", link.hash);
  openLinkedMod(link.hash);
});
openLinkedMod(window.location.hash);

const dialog = document.getElementById("square-details");
document.addEventListener("click", (event) => {
  const square = event.target.closest("button.square");
  if (!square) return;
  dialog.querySelector("h2").textContent = square.getAttribute("aria-label");
  dialog.querySelector("p").textContent = square.title;
  dialog.showModal();
});
"""


def version_sort(value):
    return tuple((0, int(token)) if token.isdigit() else (1, token.lower())
                 for token in re.split(r"(\d+)", value))


def approval_key(case_id, row):
    key = case_id, row.get("addon_content_sha256"), row.get("loader_version")
    dependency_fingerprint = row.get("dependency_fingerprint")
    return (*key, dependency_fingerprint) if dependency_fingerprint else key


def status_for(releases, cases, results, approvals, incomplete, build_registered):
    if not releases:
        if incomplete:
            return "pending", "Каталог неполный или источник недоступен."
        return "absent", "В проверенных источниках нет сборки для этой цели."
    if not build_registered:
        return "pending", "Для этой цели ещё не подключён JAR аддона."
    findings = [(case, results.get(case["id"], {})) for case in cases]
    resolved = sorted({f"{name} {dep['version']}" for _, row in findings
                       for name, dep in row.get("resolved_dependencies", {}).items()})
    resolved_detail = f" Подобраны по JAR: {', '.join(resolved)}." if resolved else ""
    failures = [result for _, result in findings if result.get("status") == "fail"]
    if failures:
        return "fail", " | ".join(f"{row['id']}: {row.get('detail', '')}" for row in failures) + resolved_detail
    if not findings or any(row.get("status") != "pass" for _, row in findings):
        issues = [f"{row['id']}: {row['detail']}" for _, row in findings
                  if row.get("status") == "pending" and row.get("detail")]
        passed = sum(row.get("status") == "pass" for _, row in findings)
        if passed:
            issues.insert(0, f"Успешных запусков {passed} из {len(findings)}.")
        return "pending", (" | ".join(issues) or "Тесты для этой ячейки ещё не завершены.") + resolved_detail
    if all(approval_key(case["id"], row) in approvals for case, row in findings):
        return "verified", f"Автоматическая и визуальная проверка. Запусков: {len(findings)}." + resolved_detail
    executed = ", ".join(case["id"] for case, _ in findings)
    return "pass", f"Хук и запуск проверены, нужна визуальная оценка. Тесты: {executed}" + resolved_detail


def physics_table(plan, results, *, expanded):
    checks = plan.get("physics_checks", {})
    if not checks:
        return ""
    targets = {target["id"]: target for target in plan["targets"]}
    cases = {case["id"]: case for case in plan["cases"]}
    versions = {file["id"]: file["version"] for file in plan["files"]}

    def endpoint(case_id, *, previous=False):
        if case_id is None:
            return "<td>—</td>"
        result = results.get(case_id, {})
        status = result.get("status", "pending")
        version = escape(versions[cases[case_id]["physics"]])
        detail = escape(result.get("detail", "Результата пока нет."))
        label = "Прошёл · минимум завышен" if previous and status == "pass" else LABELS[status]
        return f'<td title="{detail}">{version} · {label}</td>'

    rows = []
    for target_id, families in checks.items():
        target = targets[target_id]
        for family, check in families.items():
            name = escape(plan["mods"][family]["name"])
            declared = escape(check["declared"] or "—")
            previous_cell = endpoint(check.get("previous"), previous=True)
            rows.append(f'<tr><th scope="row">{escape(target["minecraft"])} · {LOADERS[target["loader"]]}</th>'
                        f'<td>{name}</td><td>{declared}</td>{endpoint(check["minimum"])}'
                        f'{previous_cell}{endpoint(check["latest"])}</tr>')
    opened = " open" if expanded else ""
    return (f'<details class="coverage"{opened}><summary>Совместимость ItemPhysic</summary>'
            '<p>Оружейные релизы проверяются со свежим ItemPhysic после успешной проверки границ. '
            'Для выпуска ниже заявленного минимума ограничение в пробной копии JAR ослабляется.</p>'
            '<div class="scroll"><table aria-label="Границы поддержки ItemPhysic"><thead><tr>'
            '<th>Minecraft и загрузчик</th><th>Мод</th><th>Минимум в JAR</th><th>Проверяемый минимум</th>'
            f'<th>Выпуск ниже</th><th>Свежий выпуск</th></tr></thead><tbody>{"".join(rows)}</tbody>'
            '</table></div></details>')


def matrix_filters(games, statuses):
    controls = []
    if len(games) > 1:
        options = "".join(f'<option>{escape(game)}</option>' for game in games)
        controls.append('<select name="minecraft" aria-label="Версия Minecraft">'
                        f'<option value="">Все версии Minecraft</option>{options}</select>')
    if len(statuses) > 1:
        options = "".join(f'<option value="{status}">{label}</option>'
                          for status, label in LABELS.items() if status in statuses)
        controls.append('<select name="status" aria-label="Статус проверки">'
                        f'<option value="">Все статусы</option>{options}</select>')
    if not controls:
        return ""
    return (f'<div class="matrix-filters" hidden>{"".join(controls)}</div>'
            '<p class="matrix-empty" role="status" hidden>Подходящих проверок нет.</p>')


def weapon_matrices(plan, targets, cases_by_release, results, approvals):
    files_by_mod = defaultdict(list)
    for file in plan["files"]:
        files_by_mod[file["mod"]].append(file)
    ordered_games = {game: index for index, game in enumerate(plan["minecraft"])}
    targets = sorted(targets, key=lambda target: ordered_games[target["minecraft"]])
    selection = plan.get("selection", {})
    sections = []
    navigation = []
    for mod, metadata in plan["mods"].items():
        if metadata["role"] != "weapon":
            continue
        loader_rows = defaultdict(list)
        for target in targets:
            releases = defaultdict(list)
            for file in files_by_mod[mod]:
                if target["minecraft"] in file["games"] and target["loader"] in file["loaders"]:
                    releases[file["version"]].append(file)
            scheduled = {}
            for version, files in releases.items():
                cases = {case["id"]: case for file in files
                         for case in cases_by_release.get((target["id"], file["id"]), ())}
                if cases:
                    scheduled[version] = list(cases.values())
            if scheduled:
                loader_rows[target["loader"]].append((target, releases, scheduled))
        if not loader_rows:
            continue

        name = escape(metadata["name"])
        mod_id = escape(mod)
        incomplete = bool(plan["issues"].get(mod))
        navigation.append(f'<a href="#{mod_id}">{name}</a>')
        matrices = []
        choices = []
        for loader, loader_name in LOADERS.items():
            if loader not in loader_rows:
                continue
            loader_open = not matrices
            choices.append(f'<button type="button" data-choice="{loader}" '
                           f'aria-pressed="{str(loader_open).lower()}">{loader_name}</button>')
            planned_rows = loader_rows[loader]
            versions = sorted({version for _, _, scheduled in planned_rows for version in scheduled},
                              key=version_sort, reverse=True)
            columns = "".join(f'<th scope="col" data-version="{escape(version)}">'
                              f'<span class="version-label" title="{escape(version)}">{escape(version)}</span></th>'
                              for version in versions)
            rows = []
            statuses = set()
            for target, releases, scheduled in planned_rows:
                game = target["minecraft"]
                cells = []
                selected = selection.get(target["id"], {})
                for version in versions:
                    files = releases.get(version, [])
                    cases = scheduled.get(version, [])
                    if not cases and (files or incomplete):
                        detail = "Выпуск вне плана." if files else "Каталог неполный."
                        cells.append(f'<td title="{detail}"></td>')
                        continue
                    status, detail = status_for(files, cases, results, approvals, incomplete, bool(target["build"]))
                    if cases:
                        statuses.add(status)
                    reasons = []
                    for file in files:
                        if info := selected.get(file["id"]):
                            reasons.extend("Популярный выпуск." if reason == "popular" else "Свежий выпуск."
                                           for reason in info["reasons"])
                            if info["downloads"] is not None:
                                reasons.append(f"Скачиваний {info['downloads']:,}.".replace(",", " "))
                    if reasons:
                        detail = " ".join(dict.fromkeys(reasons)) + " " + detail
                    if any(case["physics"] is None for case in cases):
                        detail = f"Профиль с базовым рендером Minecraft. {detail}"
                    label = f"{game} · {loader_name} · {version} · {LABELS[status]}"
                    planned_status = f' data-status="{status}"' if cases else ""
                    cells.append(f'<td{planned_status}><button type="button" class="square {status}" '
                                 f'aria-label="{escape(label)}" title="{escape(detail)}"></button></td>')
                rows.append(f'<tr data-minecraft="{escape(game)}"><th scope="row">{escape(game)}</th>'
                            f'{"".join(cells)}</tr>')
            opened = " open" if loader_open else ""
            filters = matrix_filters([target["minecraft"] for target, _, _ in planned_rows], statuses)
            matrices.append(
                f'<details class="loader-matrix" data-loader="{loader}" name="loader-{mod_id}"{opened}>'
                f'<summary>{loader_name}</summary>{filters}'
                f'<div class="matrix-scroll"><table class="matrix" aria-label="{name} · {loader_name}">'
                f'<thead><tr><th scope="col">Minecraft</th>{columns}</tr></thead>'
                f'<tbody>{"".join(rows)}</tbody></table></div></details>'
            )
        opened = "" if sections else " open"
        sections.append(f'<details class="mod" id="{mod_id}" name="mods"{opened}><summary>{name}</summary>'
                        f'<div class="loader-options" role="group" aria-label="Загрузчик" hidden>{"".join(choices)}</div>'
                        f'{"".join(matrices)}</details>')
    return "".join(sections), "".join(navigation)


def render(plan, results, manual, destination):
    approvals = {approval_key(item["case_id"], item) for item in manual}
    builds = {target["id"]: target["build"] for target in plan["targets"]}
    test_ids = set(plan.get("test_targets", builds))
    test_targets = [target for target in plan["targets"] if target["id"] in test_ids]
    cases_by_release = defaultdict(list)
    target_counts = defaultdict(Counter)
    current_results = {}
    for case in plan["cases"]:
        build = builds[case["target"]]
        row = results.get(case["id"])
        if build and row and row.get("loader_version", build["loader_version"]) == build["loader_version"]:
            current_results[case["id"]] = row
            target_counts[case["target"]][row["status"]] += 1
        else:
            target_counts[case["target"]]["missing"] += 1
        for release_id in case["covers"]:
            cases_by_release[(case["target"], release_id)].append(case)
    counts = Counter(row["status"] for row in current_results.values())
    counts["missing"] = len(plan["cases"]) - len(current_results)
    sections, navigation = weapon_matrices(plan, test_targets, cases_by_release, current_results, approvals)
    weapon_cases = {case["id"] for case in plan["cases"] if case["covers"]}
    completed = sum(current_results.get(case_id, {}).get("status") in {"pass", "fail"} for case_id in weapon_cases)
    legend = "".join(f'<span><span class="swatch {status}" aria-hidden="true"></span>{label}</span>'
                     for status, label in LABELS.items())
    if sections:
        overview = f"Завершено {completed} из {len(weapon_cases)} оружейных проверок"
        matrices = (f'<nav aria-label="Моды">{navigation}</nav>{sections}'
                    f'<div class="legend" aria-label="Легенда">{legend}</div>')
    else:
        overview = f"Завершено {counts['pass'] + counts['fail']} из {len(plan['cases'])} проверок"
        matrices = '<p>Нет запланированных оружейных проверок.</p>' if plan.get("suite") != "physics" else ""
    registered = len({target.get("artifact_id", target["id"]) for target in plan["targets"] if target["build"]})
    coverage = []
    for target in test_targets:
        tests = target_counts[target["id"]]
        coverage.append(f'<tr><th scope="row">{escape(target["minecraft"])}</th>'
                        f'<td>{escape(target["loader"])}</td><td>{sum(tests.values())}</td>'
                        f'<td>{tests["pass"]}</td><td>{tests["fail"]}</td>'
                        f'<td>{tests["pending"]}</td><td>{tests["missing"]}</td></tr>')
    skipped = [target for target in plan["targets"] if target["id"] not in test_ids]
    excluded = ""
    if skipped:
        names = ", ".join(f'{escape(target["minecraft"])} {LOADERS[target["loader"]]}' for target in skipped)
        excluded = (f'<details><summary>Пропущенные цели ({len(skipped)})</summary>'
                    f'<p>В собранном каталоге для этих целей нет JAR ItemPhysic Full или Lite.</p>'
                    f'<p>{names}</p></details>')
    catalog_issues = ""
    if plan["issues"]:
        items = "".join(f'<li>{escape(mod)} · {escape(issue)}</li>'
                        for mod, issues in plan["issues"].items() for issue in issues)
        catalog_issues = f'<details><summary>Ошибки при сборе каталога</summary><ul>{items}</ul></details>'
    html = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Совместимость ItemPhysic Guns</title><style>{STYLES}</style></head>
<body><h1>Совместимость ItemPhysic Guns</h1>
<p class="run-summary">{overview}</p>
{matrices}
{physics_table(plan, current_results, expanded=not sections)}
<details class="coverage"><summary>Диагностика прогона</summary>
<p>JAR аддона {registered}. Целей проверки совместимости {len(test_targets)}.</p>
<div class="scroll"><table aria-label="Запуски по целям">
<thead><tr><th>Minecraft</th><th>Загрузчик</th><th>Запланировано</th>
<th>Прошли</th><th>Ошибки клиента</th><th>Ошибки раннера</th><th>Без результата</th></tr></thead>
<tbody>{"".join(coverage)}</tbody></table></div>
{catalog_issues}{excluded}</details>
<dialog id="square-details" aria-labelledby="square-title">
<h2 id="square-title"></h2><p></p><form method="dialog"><button>Закрыть</button></form>
</dialog>
<script>{SCRIPT}</script></body></html>"""
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(html, encoding="utf-8")
    return counts


def collect(directory):
    observations = defaultdict(list)
    for path in sorted(Path(directory).rglob("*.json")):
        if not re.fullmatch(r"[0-9a-f]{20}", path.stem):
            continue
        try:
            result = read_json(path)
        except (OSError, ValueError):
            continue
        if isinstance(result, dict) and result.get("id") == path.stem and result.get("status") in {"pass", "fail", "pending"}:
            if result["status"] == "fail":
                crash_dir = path.with_name(path.stem + "-crashes")
                messages = set()
                for crash in crash_dir.glob("*.txt"):
                    with crash.open(encoding="utf-8", errors="replace") as log:
                        messages.update(line.strip().removeprefix("Failure message: ") for line in log
                                        if line.strip().startswith("Failure message: "))
                if messages:
                    result["detail"] = " | ".join([result.get("detail", ""), *sorted(messages)])
            observations[path.stem].append(result)
    results = {}
    for case, rows in observations.items():
        rows.sort(key=lambda row: row["run_attempt"] if isinstance(row.get("run_attempt"), int) else 0)
        latest = rows[-1]
        if latest["status"] == "pending" and latest.get("addon_content_sha256"):
            # A runner error on retry leaves the earlier observation for the same build valid.
            previous = next((row for row in reversed(rows[:-1]) if row["status"] != "pending"
                             and row.get("addon_content_sha256") == latest["addon_content_sha256"]
                             and row.get("loader_version") == latest.get("loader_version")), None)
            if previous:
                latest = previous
        results[case] = latest
    return results
