"""Render the published-version matrix without confusing absence with an unrun test."""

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
h1 { margin: 0 0 .4rem; font-size: clamp(1.45rem, 3vw, 2rem); }
p { color: var(--subtle); }
summary { cursor: pointer; font-weight: 650; padding: .65rem 0; }
nav, .legend { display: flex; flex-wrap: wrap; gap: .45rem .75rem; align-items: center; margin: .9rem 0; }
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
.square.dimmed { opacity: .25; }
.absent { background: #000; }
.pending { background: #566578; }
.fail { background: #fa6873; }
.pass { background: #f6cf54; }
.verified { background: #47cc85; }
.mod { border-top: 1px solid var(--edge); scroll-margin-top: 1rem; }
.mod > summary { font-size: 1.1rem; }
.loader-options { display: flex; flex-wrap: wrap; gap: .45rem; margin: .65rem 0; }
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
.matrix-controls { display: flex; align-items: center; gap: .65rem; margin: .55rem 0 .75rem; font-size: .82rem; }
.matrix-controls output { min-width: 7rem; text-align: center; color: var(--subtle); }
.matrix-controls button, dialog button { cursor: pointer; }
.matrix-controls button:disabled { cursor: default; opacity: .4; }
.filters { display: flex; flex-wrap: wrap; gap: .6rem; margin: 0 0 .8rem; }
.filters label { display: grid; flex: 1 1 9rem; gap: .25rem; color: var(--subtle); font-size: .83rem; }
.filters input:not([type=checkbox]), .filters select, .matrix-controls button, .loader-options button, dialog button {
  padding: .4rem .55rem; border: 1px solid var(--edge); border-radius: .35rem;
  background: #202e40; color: #eef3f8; font: inherit;
}
.filters .checkbox { display: flex; align-items: center; flex: 1 1 100%; }
.coverage { margin-top: .75rem; }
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
@media (max-width: 25rem) {
  :root { --square: 1.12rem; }
  .matrix { border-spacing: .2rem .24rem; }
  .loader-matrix { padding-inline: .5rem; }
}
"""
SCRIPT = """
const filters = document.getElementById("matrix-filters");
const mobile = window.matchMedia("(max-width: 40rem)");
const matrices = Array.from(document.querySelectorAll(".loader-matrix"), (element) => {
  const table = element.querySelector(".matrix");
  return {
    element,
    table,
    columns: Array.from(table.tHead.rows[0].cells).slice(1),
    rows: Array.from(table.tBodies[0].rows, (row) => ({
      row, cells: Array.from(row.cells).slice(1),
    })),
    controls: element.querySelector(".matrix-controls"),
    empty: element.querySelector(".matrix-empty"),
    page: 0,
  };
});

function showMatrix(matrix, values) {
  const minecraft = values.get("minecraft");
  const version = values.get("version").trim().toLowerCase();
  const status = values.get("status");
  const pageSize = mobile.matches ? 8 : 18;
  const visibleRows = matrix.rows.filter(({row}) => !minecraft || row.dataset.minecraft === minecraft);
  const columns = matrix.columns.flatMap((header, index) => {
    const available = values.has("all") || header.dataset.available === "yes";
    const matched = available && header.dataset.version.toLowerCase().includes(version) &&
      (!status || visibleRows.some(({cells}) => cells[index].firstElementChild.dataset.status === status));
    return matched ? [index] : [];
  });
  const pages = Math.ceil(columns.length / pageSize);
  matrix.page = Math.max(0, Math.min(matrix.page, pages - 1));
  const start = matrix.page * pageSize;
  const displayed = new Set(columns.slice(start, start + pageSize));
  const empty = !columns.length || !visibleRows.length;
  matrix.table.hidden = empty;
  matrix.empty.hidden = !empty;
  matrix.controls.hidden = empty || pages <= 1;
  matrix.columns.forEach((header, index) => { header.hidden = !displayed.has(index); });
  for (const {row, cells} of matrix.rows) {
    row.hidden = minecraft && row.dataset.minecraft !== minecraft;
    cells.forEach((cell, index) => {
      cell.hidden = !displayed.has(index);
      cell.firstElementChild.classList.toggle("dimmed",
        Boolean(status && cell.firstElementChild.dataset.status !== status));
    });
  }
  const [previous, label, next] = matrix.controls.children;
  previous.disabled = matrix.page === 0;
  next.disabled = matrix.page >= pages - 1;
  label.value = (start + 1) + "–" + Math.min(start + pageSize, columns.length) + " из " + columns.length;
}

function updateMatrices(resetPage) {
  const values = new FormData(filters);
  const loader = values.get("loader");
  for (const matrix of matrices) {
    if (resetPage) matrix.page = 0;
    matrix.element.hidden = Boolean(loader && matrix.element.dataset.loader !== loader);
    matrix.choice.hidden = matrix.element.hidden;
    if (!matrix.element.hidden) {
      if (loader) selectLoader(matrix);
      showMatrix(matrix, values);
    }
  }
}

function selectLoader(matrix) {
  matrix.element.open = true;
  for (const choice of matrix.choice.parentElement.children) {
    choice.setAttribute("aria-pressed", String(choice === matrix.choice));
  }
}

for (const matrix of matrices) {
  const options = matrix.element.closest(".mod").querySelector(".loader-options");
  matrix.choice = options.querySelector('[data-choice="' + matrix.element.dataset.loader + '"]');
  matrix.choice.addEventListener("click", () => selectLoader(matrix));
  options.hidden = false;
  if (matrix.element.open) selectLoader(matrix);
  matrix.controls.addEventListener("click", (event) => {
    const direction = event.target.dataset.direction;
    if (!direction) return;
    matrix.page += Number(direction);
    showMatrix(matrix, new FormData(filters));
  });
}
filters.addEventListener("input", () => updateMatrices(true));
filters.addEventListener("submit", (event) => event.preventDefault());
mobile.addEventListener("change", () => updateMatrices(true));
document.getElementById("filter-options").hidden = false;
document.documentElement.classList.add("interactive");
updateMatrices(false);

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
document.querySelector("nav").addEventListener("click", (event) => {
  const link = event.target.closest("a");
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (window.location.hash !== link.hash) history.pushState(null, "", link.hash);
  openLinkedMod(link.hash);
});
openLinkedMod(window.location.hash);

const dialog = document.getElementById("square-details");
document.addEventListener("click", (event) => {
  const square = event.target.closest(".square");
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


def render(plan, results, manual, destination):
    approvals = {approval_key(item["case_id"], item) for item in manual}
    builds = {target["id"]: target["build"] for target in plan["targets"]}
    test_ids = set(plan.get("test_targets", builds))
    test_targets = [target for target in plan["targets"] if target["id"] in test_ids]
    target_pairs = {(target["minecraft"], target["loader"]) for target in test_targets}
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
    all_files = defaultdict(list)
    for file in plan["files"]:
        if "test_targets" not in plan or any((game, loader) in target_pairs
                                             for game in file["games"] for loader in file["loaders"]):
            all_files[file["mod"]].append(file)
    by_game = defaultdict(list)
    for target in test_targets:
        by_game[target["minecraft"]].append(target)
    games = [game for game in plan["minecraft"] if game in by_game]

    counts = Counter(row["status"] for row in current_results.values())
    counts["missing"] = len(plan["cases"]) - len(current_results)
    version_counts = {mod: len({file["version"] for file in all_files[mod]}) for mod in plan["mods"]}
    first_mod = min((mod for mod, count in version_counts.items() if count), key=version_counts.get, default=None)
    sections = []
    navigation = []
    for mod, metadata in plan["mods"].items():
        name = escape(metadata["name"])
        navigation.append(f'<a href="#{escape(mod)}">{name}</a>')
        mod_files = all_files[mod]
        versions = sorted({file["version"] for file in mod_files}, key=version_sort, reverse=True)
        releases_by_version = defaultdict(list)
        for file in mod_files:
            releases_by_version[file["version"]].append(file)
        issues = plan["issues"].get(mod, [])
        warnings = "".join(f"<p>{escape(issue)}</p>" for issue in issues)
        if not versions:
            sections.append(f'<details class="mod" id="{escape(mod)}" name="mods"><summary>{name}</summary>{warnings}'
                            '<p>Файлы для заданного диапазона не найдены.</p></details>')
            continue
        matrix_rows = defaultdict(list)
        published = defaultdict(set)
        for game in games:
            for target in by_game[game]:
                cells = []
                loader = target["loader"]
                neighbor = plan.get("neighbor_physics", {}).get(target["id"])
                for version in versions:
                    releases = [file for file in releases_by_version[version] if target["loader"] in file["loaders"]
                                and (game in file["games"] or
                                     (metadata["role"] == "physics" and neighbor in file["games"]))]
                    if releases or issues:
                        published[loader].add(version)
                    run_cases = {case["id"]: case for file in releases
                                 for case in cases_by_release[(target["id"], file["id"])]}
                    status, detail = status_for(releases, list(run_cases.values()), current_results, approvals,
                                                bool(issues), bool(target["build"]))
                    if neighbor and releases and all(game not in file["games"] for file in releases):
                        detail = f"Экспериментальный JAR для Minecraft {neighbor}. {detail}"
                    if any(case["physics"] is None for case in run_cases.values()):
                        detail = f"Профиль с базовым рендером Minecraft. {detail}"
                    label = f"{game} · {LOADERS[loader]} · {version} · {LABELS[status]}"
                    cells.append(f'<td><button type="button" class="square {status}" data-status="{status}" '
                                 f'aria-label="{escape(label)}" title="{escape(detail)}"></button></td>')
                matrix_rows[loader].append(f'<tr data-minecraft="{escape(game)}">'
                                           f'<th scope="row">{escape(game)}</th>{"".join(cells)}</tr>')
        first_loader = max(matrix_rows, key=lambda loader: len(published[loader]), default=None)
        matrices = []
        choices = []
        for loader in LOADERS:
            if loader not in matrix_rows:
                continue
            rows = matrix_rows[loader]
            columns = "".join(
                f'<th scope="col" data-version="{escape(version)}" '
                f'data-available="{"yes" if version in published[loader] else "no"}">'
                f'<span class="version-label" title="{escape(version)}">{escape(version)}</span></th>'
                for version in versions
            )
            loader_name = LOADERS[loader]
            loader_open = " open" if loader == first_loader else ""
            choices.append(f'<button type="button" data-choice="{loader}" aria-pressed="false">{loader_name}</button>')
            matrices.append(
                f'<details class="loader-matrix" data-loader="{loader}" name="loader-{escape(mod)}"{loader_open}>'
                f'<summary>{loader_name}</summary>'
                '<div class="matrix-controls" hidden>'
                '<button type="button" data-direction="-1" aria-label="Предыдущие выпуски">←</button>'
                '<output aria-live="polite"></output>'
                '<button type="button" data-direction="1" aria-label="Следующие выпуски">→</button></div>'
                '<p class="matrix-empty" hidden>Подходящих выпусков нет.</p>'
                f'<div class="matrix-scroll"><table class="matrix" aria-label="{name} · {loader_name}">'
                f'<thead><tr><th scope="col">Minecraft</th>{columns}</tr></thead>'
                f'<tbody>{"".join(rows)}</tbody></table></div></details>'
            )
        opened = " open" if mod == first_mod else ""
        sections.append(f'<details class="mod" id="{escape(mod)}" name="mods"{opened}>'
                        f'<summary>{name}</summary>{warnings}'
                        f'<div class="loader-options" role="group" aria-label="Загрузчик" hidden>{"".join(choices)}</div>'
                        f'{"".join(matrices)}</details>')

    legend = "".join(f'<span><span class="swatch {status}" aria-hidden="true"></span>{label}</span>'
                     for status, label in LABELS.items())
    registered = sum(bool(target["build"]) for target in plan["targets"])
    coverage = []
    for target in test_targets:
        tests = target_counts[target["id"]]
        coverage.append(f'<tr><th scope="row">{escape(target["minecraft"])}</th>'
                        f'<td>{escape(target["loader"])}</td><td>{sum(tests.values())}</td>'
                        f'<td>{tests["pass"]}</td><td>{tests["fail"]}</td>'
                        f'<td>{tests["pending"]}</td><td>{tests["missing"]}</td></tr>')
    game_options = "".join(f'<option>{escape(game)}</option>' for game in games)
    loader_options = "".join(f'<option value="{loader}">{LOADERS[loader]}</option>'
                             for loader in dict.fromkeys(target["loader"] for target in test_targets))
    status_options = "".join(f'<option value="{status}">{label}</option>' for status, label in LABELS.items())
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
        catalog_issues = f'<details open><summary>Ошибки при сборе каталога</summary><ul>{items}</ul></details>'
    html = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Совместимость ItemPhysic Guns</title><style>{STYLES}</style></head>
<body><h1>Совместимость ItemPhysic Guns</h1>
<p>Завершено {counts["pass"] + counts["fail"]} из {len(plan["cases"])} профилей.
Успешно {counts["pass"]}, ошибок клиента {counts["fail"]}, ошибок раннера {counts["pending"]},
без результата {counts["missing"]}.</p>
{catalog_issues}
<div class="legend" aria-label="Легенда">{legend}</div>
<p>Строки — версии Minecraft, столбцы — версии мода. Нажмите на квадрат для деталей.</p>
<nav aria-label="Моды">{"".join(navigation)}</nav>
<details id="filter-options" hidden><summary>Фильтры</summary>
<form class="filters" id="matrix-filters" aria-label="Фильтры матриц">
<label>Minecraft<select name="minecraft"><option value="">Все версии</option>{game_options}</select></label>
<label>Загрузчик<select name="loader"><option value="">Все загрузчики</option>{loader_options}</select></label>
<label>Версия мода<input type="search" name="version" placeholder="Например, 1.8"></label>
<label>Статус<select name="status"><option value="">Все статусы</option>{status_options}</select></label>
<label class="checkbox"><input type="checkbox" name="all">Все выпуски на каждом загрузчике</label>
</form></details>
{"".join(sections)}
<details class="coverage"><summary>Запуски по версиям Minecraft и загрузчикам</summary>
<p>Целей сборки аддона {registered}. Целей проверки совместимости {len(test_targets)}.</p>
<div class="scroll"><table aria-label="Запуски по целям">
<thead><tr><th>Minecraft</th><th>Загрузчик</th><th>Запланировано</th>
<th>Прошли</th><th>Ошибки клиента</th><th>Ошибки раннера</th><th>Без результата</th></tr></thead>
<tbody>{"".join(coverage)}</tbody></table></div></details>
{excluded}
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
