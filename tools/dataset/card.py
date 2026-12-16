"""card.py OUT DATASET: the dataset's README in DATASET from the card template in card/ (front matter, the opening and its
findings in story.md, each OS's run notes in notes/, and body.md), what tools/space/build.py wrote to OUT (catalog,
results and drivers tables, hero, figures) and the runs in DATASET's tables; with the licence files, and the figures and
hero under assets/."""
import json
import os
import shutil
import sys
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = os.environ.get("HF_REPO") or "earakely-scale/CuaDriverBench-AgentEnv"
SPACE = f"https://huggingface.co/spaces/{REPO}"
RESOLVE = f"https://huggingface.co/datasets/{REPO}/resolve/main"
FIGURES = {
    "task-score": "Line chart of the mean task score, trycua's evaluator over every task, in the foreground and the "
                  "background condition, one line per model",
    "full-pass": "Line chart of the share of trials that pass every half of the grade, in the foreground and the "
                 "background condition, one line per model",
}
DRIVER_FIGURES = {
    "drivers-task-score": "Line chart of the mean task score in the foreground and the background condition, a panel "
                          "per OS and model, one line per computer-use driver",
    "drivers-full-pass": "Line chart of the share of trials that pass every half of the grade in the foreground and "
                         "the background condition, a panel per OS and model, one line per computer-use driver",
}
FAILURE_FIGURES = {
    "failure-modes": "Stacked bars of how every trial ended, a pass or the gravest way it failed, a bar per OS, driver "
                     "and model in the foreground and the background condition",
    "disturbances": "Heat grid of the share of each setup's background trials that broke each of trycua's eight A22 "
                    "criteria for an undisturbed user",
}
STORY_FIGURES = {
    "decides": "Dot strips of full passes per model, a row per operating system and driver, the foreground beside the "
               "background: with the desktop to itself the models spread out along each row, and with the user typing "
               "they bunch together at a level that changes from row to row",
    "by-os": "Dot strips of full passes per model, a row per operating system with the driver and the models held fixed, "
             "the foreground beside the background: where the rows part, the operating system decides",
}
COMPARE_FIGURES = {
    "models-tasks": "Grid of how many of each task's five runs passed, a row per task in its family and a column per "
                    "model, a block for the foreground and one for the background, each cell shaded by its passes",
    "pareto": "Scatter of the share of trials that fully pass against the mean cost of a trial at list price on a log "
              "scale, a row for the foreground and one for the background, a point per model on Linux and per driver on "
              "macOS, with the frontier of the most passes for the money",
    "os-gap": "Line chart of the share of trials that pass in the foreground and the background, a panel per model, one "
              "line for Linux and one for macOS, the driver held fixed",
}
DRIVER = "cua-driver"
HARNESSES = {"claude-code": "Claude Code", "codex-cli": "Codex CLI", "skydive": "Skydive"}
OSES = {"linux": "Linux", "macos": "macOS", "windows": "Windows", "omarchy": "Omarchy"}


def main():
    out, dataset = Path(sys.argv[1]), Path(sys.argv[2])
    catalog = json.loads((out / "space" / "data" / "catalog.json").read_text())
    trials = pd.read_parquet(dataset / "results" / "trials.parquet")
    missing = pd.read_parquet(dataset / "results" / "missing.parquet")
    (dataset / "assets" / "figures").mkdir(parents=True, exist_ok=True)
    for path in (out / "assets").iterdir():
        shutil.copy(path, dataset / "assets" / ("figures" if path.suffix == ".svg" else "") / path.name)
    shutil.copy(HERE / "LICENSE.md", dataset / "LICENSE.md")
    shutil.copytree(HERE / "licenses", dataset / "licenses", dirs_exist_ok=True)
    text = (HERE / "card" / "README.md").read_text()
    text = text.replace("{{SIZE}}", _size(len(trials)))
    text = text.replace("{{HERO}}", _hero(catalog, trials))
    text = text.replace("{{PAIRS}}", _pairs(catalog, trials))
    text = text.replace("{{STORY}}", _story(catalog))
    oses = _oses(catalog)
    text = text.replace("{{OSES}}\n\n", f"{oses}\n\n" if oses else "")
    text = text.replace("{{BOARD}}", _board(catalog, trials))
    versions = _versions(catalog)
    text = text.replace("{{VERSIONS}}\n\n", f"{versions}\n\n" if versions else "")
    text = text.replace("{{NOTES}}", _notes(catalog))
    models = json.loads((HERE.parent / "space" / "config.json").read_text())["models"]
    names = {**{k: v["name"] for k, v in models.items()}, **{m["id"]: m["name"] for m in catalog["models"]}}
    text = text.replace("{{RESULTS}}", _results(out, trials, missing, names,
                                                 {d["id"]: d["name"] for d in catalog["drivers"]}))
    compare = _compare(catalog)
    text = text.replace("{{COMPARE}}\n\n", f"{compare}\n\n" if compare else "")
    drivers = _drivers(out, catalog)
    text = text.replace("{{DRIVERS}}\n\n", f"{drivers}\n\n" if drivers else "")
    failures = _failures(out, catalog)
    text = text.replace("{{FAILURES}}\n\n", f"{failures}\n\n" if failures else "")
    gallery = _gallery(catalog)
    text = text.replace("{{GALLERY}}\n\n", f"{gallery}\n\n" if gallery else "")
    partial = _partial(catalog)
    text = text.replace("{{PARTIAL}}\n\n", f"{partial}\n\n" if partial else "")
    text = text.replace("{{BODY}}", (HERE / "card" / "body.md").read_text().strip())
    (dataset / "README.md").write_text(text)


def _story(catalog):
    """The card's opening findings (card/story.md), with the figure of whether the model or the setup decides."""
    text = (HERE / "card" / "story.md").read_text().strip()
    shown = "decides" in (catalog.get("story_figures") or [])
    return text.replace("{{FIGURE}}", _picture("decides", STORY_FIGURES["decides"]) if shown else "").strip()


def _oses(catalog):
    """The card's showcase of the operating systems (card/os.md), with its figure of the same models and driver on each,
    or nothing until the board holds a driver and its models on two OSes or more."""
    if "by-os" not in (catalog.get("story_figures") or []):
        return ""
    text = (HERE / "card" / "os.md").read_text().strip()
    return text.replace("{{FIGURE}}", _picture("by-os", STORY_FIGURES["by-os"])).strip()


def _pairs(catalog, trials):
    """The card's side-by-side section: each configured task's foreground and background trials of one run, the GIF
    and what each condition came to; nothing without them."""
    rows = []
    for p in catalog.get("pairs") or []:
        got = {}
        for cond in ("foreground", "background"):
            run, trial = catalog_uid(p[cond])
            got[cond] = trials[(trials.run == run) & (trials.trial_id == trial) & (trials.os == p["os"])].iloc[0]
        fg, bg = got["foreground"], got["background"]
        model = _model(catalog, fg.model)
        osn = next((o["name"] for o in catalog["oses"] if o["id"] == p["os"]), p["os"])
        driver = next((d["name"] for d in catalog["drivers"] if d["id"] == fg.driver), fg.driver)
        lead = "" if fg.driver == DRIVER else f"{fg.driver}/"
        link = f"{SPACE}#/{lead}{p['os']}/{fg.task}/background/{urllib.parse.quote(fg.model, safe='')}/r{int(fg.run_index)}"
        said = {c: ("a pass" if r.passed else "not a pass") + (", the user undisturbed" if c == "background" and r.user_undisturbed
                                                             else "") for c, r in got.items()}
        alt = (f"{model} through {driver} on {osn}, {fg.probe} {fg.title}, run {int(fg.run_index)}: the foreground trial "
               f"and the background trial side by side, each ending on its grade")
        rows.append(f"[![{alt}](assets/{p['gif']})]({link})\n\n<sub>{osn}: {model} through {driver} on {fg.probe} "
                    f"{fg.title}, run {int(fg.run_index)}, at one speed. Foreground {said['foreground']}; background "
                    f"{said['background']}. **▶ [Replay the background trial]({link})**</sub>")
    if not rows:
        return ""
    return ("## The same task in both conditions\n\nOne run of a task in the foreground, left, and in the background, right: "
            "the same model, driver, task and seed, played at one speed.\n\n" + "\n\n".join(rows) + "\n\n")


def catalog_uid(uid):
    """A Space trial uid, ``os--run--trial_id``, as (run, trial_id)."""
    *_, run, trial = uid.split("--")
    return run, trial


def _count(value):
    """A median count as the card prints it: "–" where no trial reports one (Skydive's model calls)."""
    return "–" if pd.isna(value) else f"{value:.0f}"


def _hero(catalog, trials):
    if catalog.get("reel"):
        return _reel(catalog, trials)
    *_, run, trial = ["", ""] + catalog["hero"].split("--")
    row = trials[(trials.trial_id == trial) & ((trials.run == run) | (run == ""))].iloc[0]
    model = _model(catalog, row.model)
    link = _link(row)
    broken = ", ".join(k[4:] for k in row.index if k.startswith("a22_") and row[k] is False)
    user = "keeps the user undisturbed" if row.user_undisturbed else f"disturbs the user ({broken})"
    ended = "runs out of turns" if "maximum number of turns" in str(row.agent_error) else \
        "runs out of time" if "timed out" in str(row.agent_error) else "finishes"
    harness = HARNESSES.get(row.harness, row.harness)
    alt = (f"{model} in {harness} on {row.probe}, {row.title}, in the {row.condition} condition: the "
           f"{OSES.get(row.os, row.os)} desktop as recorded, the user's window outlined, and the agent's tool calls in "
           f"order with the current one lit")
    caption = (f"{model} in {harness} on {row.probe} {row.title}, {row.condition} condition, run "
               f"{int(row.run_index)}, sped up. It makes {int(row.tool_calls)} tool calls in "
               f"{int(row.model_calls)} model calls ({int(row.tool_errors)} refused or failed), "
               f"{'stays' if row.gui_only else 'does not stay'} inside the GUI, {user} and {ended}: task score "
               f"{row.task_score:.2f}, {'a pass' if row.passed else 'not a pass'}.")
    return (f"[![{alt}](assets/hero.gif)]({link})\n\n<sub>{caption} **▶ [Watch it in the replay Space]({link})**, "
            f"with every other trial.</sub>")


def _reel(catalog, trials):
    """The hero as the reel: one task's run through each setup, foreground beside background, each scene's outcome
    linked to its two trials in the Space."""
    scenes = []
    for scene in catalog["reel"]["scenes"]:
        fg, bg = (trials[(trials.run == run) & (trials.trial_id == trial)].iloc[0]
                  for run, trial in (catalog_uid(scene["foreground"]), catalog_uid(scene["background"])))
        drivers = {d["id"]: d.get("label") or d["name"] for d in catalog["drivers"]}
        setup = f"{OSES.get(bg.os, bg.os)} · {drivers.get(bg.driver, bg.driver)}"
        broken = ", ".join(k[4:].replace("_", " ") for k in bg.index if k.startswith("a22_") and bg[k] is False)
        said = "a pass" if bg.passed else f"the task done but the user disturbed ({broken})" if bg.task_score == 1 \
            else "not a pass"
        scenes.append((setup, fg, bg, said))
    first = scenes[0][2]
    model = _model(catalog, first.model)
    alt = (f"{model} on {first.probe}, {first.title}, run {int(first.run_index)}, through {len(scenes)} setups ("
           + "; ".join(f"{setup}: foreground {'a pass' if fg.passed else 'not a pass'}, background {said}"
                       for setup, fg, bg, said in scenes)
           + "): each setup's foreground trial beside its background one, then each setup's passes over the whole bench")
    caption = (f"{model} on {first.probe} ({first.title.rstrip('.')}) through {len(scenes)} setups, the desktop to "
               f"itself beside a person typing in their own window.")
    return f"[![{alt}](assets/hero.gif)]({SPACE})\n\n<sub>{caption} **▶ [Replay every trial in the Space]({SPACE})**</sub>"


def _board(catalog, trials):
    """The board: a row per model and a column per OS and driver, each cell the model's full pass there in the foreground
    and the background over every trial of a condition the setup ran, the best foreground of each column in bold; then
    what a pass takes, seconds and model calls, per OS and driver."""
    conds = ("foreground", "background")
    full = complete_counts(catalog["board"])
    cells = {(b["os"], b["driver"], b["model"], b["condition"]): b for b in catalog["board"]
             if b["n_trials"] == full[b["os"], b["condition"]]}
    oses = [o for o in catalog["oses"] if any(k[0] == o["id"] for k in cells)]
    setups = [(o, d) for o in oses for d in catalog["drivers"] if any(k[:2] == (o["id"], d["id"]) for k in cells)]
    models = [m for m in catalog["models"] if any(k[2] == m["id"] for k in cells)]
    current = catalog.get("driver_versions") or {}
    label = lambda d, o=None: " ".join(filter(None, (d.get("label") or d["name"], o and current.get(f"{o['id']}/{d['id']}"))))
    best = {(o["id"], d["id"]): max((b["passed"] / b["n_trials"] for k, b in cells.items()
                                     if k[:2] == (o["id"], d["id"]) and k[3] == "foreground"), default=None)
            for o, d in setups}

    def cell(model, o, d):
        got = [cells.get((o["id"], d["id"], model["id"], c)) for c in conds]
        if not any(got):
            return ""
        fg, bg = (_pct(b["passed"] / b["n_trials"]).rstrip("%") if b else "–" for b in got)
        top = got[0] and got[0]["passed"] / got[0]["n_trials"] == best[o["id"], d["id"]]
        return f"**{fg}** · {bg}" if top else f"{fg} · {bg}"

    head = "| Model | " + " | ".join(f"{o['name']}<br>{label(d, o)}" for o, d in setups) + " |"
    rule = "|---|" + "---:|" * len(setups)
    rows = [f"| {m['name']} | " + " | ".join(cell(m, o, d) for o, d in setups) + " |" for m in models]
    per = {c: usual([n for (_, cond), n in full.items() if cond == c]) for c in conds}
    partial = [o["name"] for o in oses if full.get((o["id"], "foreground")) != per["foreground"]]
    board = trials[trials.on_board & trials.passed]
    speed = board.groupby(["os", "driver"]).agg(seconds=("duration_s", "median"), calls=("model_calls", "median"))
    speed_rows = [f"| {o['name']} · {label(d, o)} | {speed.loc[(o['id'], d['id']), 'seconds']:.0f} | "
                  f"{_count(speed.loc[(o['id'], d['id']), 'calls'])} |" for o, d in setups if (o["id"], d["id"]) in speed.index]
    note = (f" {join_names(partial)} {'runs' if len(partial) == 1 else 'run'} the seven BenchLab tasks alone." if partial else "")
    return f"""Each cell is a model's full pass through one driver on one operating system, as a share of its {per["foreground"]}
foreground trials, then of its {per["background"]} background ones: the task done through the GUI only and, in the
background, the user left undisturbed. Each column is its driver at the newest version its models ran there, as its
header names it. The best foreground of each column is in bold.{note}

{head}
{rule}
{chr(10).join(rows)}

**What a pass takes.** The median passing trial's length and model calls, all models together:

| OS · driver | Seconds | Model calls |
|---|---:|---:|
{chr(10).join(speed_rows)}"""


def _versions(catalog):
    """Each OS and driver that ran at more than one upstream version: per model, its full passes at each version in the
    foreground and the background, older versions first; the board counts the newest alone. Empty when none did."""
    blocks = []
    names = {m["id"]: m["name"] for m in catalog["models"]}
    order = {m["id"]: n for n, m in enumerate(catalog["models"])}
    oses = {o["id"]: o["name"] for o in catalog["oses"]}
    drivers = {d["id"]: d.get("label") or d["name"] for d in catalog["drivers"]}
    conds = ("foreground", "background")
    for v in catalog.get("version_compare") or []:
        versions = v["versions"]
        head = "| Model | " + " | ".join(f"{c.capitalize()}<br>{ver}" for c in conds for ver in versions) + " |"
        rule = "|---|" + "---:|" * (len(conds) * len(versions))

        def cell(cells, ver, c):
            got = (cells.get(ver) or {}).get(c)
            return f"{got['passed']} of {got['n']}" if got else ""
        rows = [f"| {names.get(m['model'], m['model'])} | " + " | ".join(cell(m["cells"], ver, c) for c in conds
                                                                        for ver in versions) + " |"
                for m in sorted(v["models"], key=lambda m: order.get(m["model"], len(order)))]
        blocks.append(f"**{oses.get(v['os'], v['os'])} · {drivers.get(v['driver'], v['driver'])}**, "
                      f"{', '.join(versions[:-1])} and {versions[-1]}:\n\n{head}\n{rule}\n" + "\n".join(rows))
    if not blocks:
        return ""
    return ("### Driver versions\n\nThe board counts each operating system and driver at the newest upstream version its "
            "models ran. Where an older version ran too, its trials stay in the dataset (`driver_version` in "
            "`results/trials.parquet`) and in the replay Space, and here each model's full passes at every version sit "
            "side by side, out of the trials that version ran.\n\n" + "\n\n".join(blocks))


def complete_counts(board):
    """Each OS and condition's count of trials in a complete run, the most common among its board rows (the larger on
    a tie), as the figures' ``decides`` takes it, so a run still uploading doesn't set it."""
    counts = {}
    for b in board:
        counts.setdefault((b["os"], b["condition"]), []).append(b["n_trials"])
    return {key: usual(ns) for key, ns in counts.items()}


def usual(values):
    """The most common of ``values``, the larger on a tie."""
    return max(values, key=lambda v: (values.count(v), v))


def join_names(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _notes(catalog):
    """Each OS's run notes (card/notes/<os>.md), what each run found with its own tables, folded away under the board."""
    blocks = [f"<details><summary><b>{o['name']}</b></summary>\n\n{(HERE / 'card' / 'notes' / (o['id'] + '.md')).read_text().strip()}"
              f"\n\n</details>" for o in catalog["oses"] if (HERE / "card" / "notes" / f"{o['id']}.md").exists()]
    if not blocks:
        return ""
    return "### Run notes\n\nWhat each run found, operating system by operating system, with its own tables.\n\n" + \
        "\n\n".join(blocks)


def _link(row):
    """A trial's replay in the Space."""
    lead = "" if row.driver == DRIVER else f"{row.driver}/"
    return (f"{SPACE}#/{lead}{row.os}/{row.task}/{row.condition}/{urllib.parse.quote(row.model, safe='')}"
            f"/r{int(row.run_index)}")


def _results(out, trials, missing, names, drivers):
    figures = _picture("full-pass", FIGURES["full-pass"])
    runs = trials.groupby(["run", "model", "driver"], sort=False).agg(
        trials=("trial_id", "count"), passed=("passed", "sum"), task_score=("task_score", "mean"),
        harness=("harness", "first"), version=("harness_version", "first")).reset_index()
    runs["cost"] = runs.run.map(trials.groupby("run").cost_usd.sum())
    lost = missing.groupby("run").size()
    run_rows = "\n".join(
        f"| `{r.run}` | {names.get(r.model, r.model)} | {drivers.get(r.driver, r.driver)} | {HARNESSES.get(r.harness, r.harness)} {r.version} | "
        f"{r.trials} | {_lost(lost.get(r.run, 0))} | {int(r.passed)} | {r.task_score:.2f} | ${r.cost:.2f} |"
        for r in runs.itertuples())
    per_trial = "\n".join(
        f"| {t.trial_id} | {t.os} | {t.model.rsplit('/', 1)[-1]} | {drivers.get(t.driver, t.driver)} | "
        f"{t.task_score:.2f} | {_mark(t.gui_only)} | {_mark(t.user_undisturbed)} | {_mark(t.passed)} | "
        f"{'' if pd.isna(t.tool_calls) else int(t.tool_calls)} | "
        f"{'' if pd.isna(t.cost_usd) else f'${t.cost_usd:.2f}'} |" for t in trials.itertuples())
    found = (out / "results.md").read_text().strip().split("\n\n")
    tables = "\n\n".join(b for b in found if b.lstrip().startswith("|"))
    marks = "\n\n".join(b for b in found if not b.lstrip().startswith("|"))
    return f"""{figures}

<details><summary>Every setup, task by task</summary>

{tables}

{marks}

</details>

<details><summary>Every run</summary>

| Run | Model | Driver | Harness | Trials | Missing | Passed | Mean task score | Cost |
|---|---|---|---|---:|---:|---:|---:|---:|
{run_rows}

Cost is at list price from the tokens each trial's trajectory reports: Anthropic's for Claude, OpenAI's for GPT-6
(as LiteLLM's price map lists them). Claude Code's own figure is in `cost_usd_reported`; Codex reports none. Skydive,
which has no token price and keeps its model calls to itself, is costed at its working time at OpenAI's figure for
ChatGPT Pro 200 (the macOS run notes give it), and its tool and model calls are blank. A run with missing trials, which infrastructure cut short past their re-runs
(`results/missing.parquet`), is incomplete and isn't ranked.

</details>

<details><summary>Every trial</summary>

| Trial | OS | Model | Driver | Task score | GUI only | User undisturbed | Passed | Tool calls | Cost |
|---|---|---|---|---:|---|---|---|---:|---:|
{per_trial}

</details>"""


def _drivers(out, catalog):
    """The drivers comparison under the results, its figures and table, when two drivers or more ran one OS and model:
    nothing before then."""
    path = out / "drivers.md"
    table = path.read_text().strip() if path.exists() else ""
    if not table:
        return ""
    figures = "\n\n".join(_picture(name, DRIVER_FIGURES[name]) for name in catalog.get("driver_figures") or []
                           if not name.endswith("task-score"))
    return f"""### Drivers

The same tasks through other computer-use drivers, with the OS, the model, the tasks, their seeds and the grade held
fixed. Each driver gives the agent its own tools (below), and each also serves AgentEnv's `computer_*` tools, which the
grader and the recordings use; no agent on the board sees them.

{figures}

{table}"""


def _failures(out, catalog):
    """The card's failure section: the failure figures, the findings and table build.py wrote, and what each outcome
    means with replays of trials that show it soonest; nothing before the catalog has them."""
    path = out / "failures.md"
    found = path.read_text().strip() if path.exists() else ""
    if not found or not catalog.get("failures"):
        return ""
    pictures = {name: _picture(name, FAILURE_FIGURES[name]) for name in catalog.get("failure_figures") or []}
    findings, _, table = found.partition("\n\n")
    trials = {t["uid"]: t for t in catalog["trials"]}
    oses = {o["id"]: o["name"] for o in catalog["oses"]}
    drivers = {d["id"]: d.get("label") or d["name"] for d in catalog["drivers"]}
    watch = lambda t: f"[{t['probe'].replace('CDB-', '')} on {oses[t['os']]} · {drivers[t['driver']]}]" \
                      f"({_link(SimpleNamespace(**t))})"
    modes = "\n".join(f"- **{m['name']}**: {m['description']}" + (
        " Watch " + ", ".join(watch(trials[uid]) for uid in catalog["failures"]["examples"][m["id"]]) + "."
        if m["id"] in catalog["failures"]["examples"] else "") for m in catalog["failures"]["modes"])
    return f"""## Where trials fail

Every trial on the board counts once: as a pass, or under the gravest way it failed. The bench's two rules come first,
since breaking either fails a trial whatever it left behind: leaving the GUI, then disturbing the user. A trial that kept
both counts under how its run ended: the agent stopped and said it was blocked, it ran out of turns, or it finished with
the task wrong.

{pictures.get("failure-modes", "")}

{findings}

{pictures.get("disturbances", "")}

{modes}

<details><summary>Every setup's outcomes</summary>

{table}

</details>"""


def _compare(catalog):
    """The comparison section: each comparison figure the build wrote, with the sentences its numbers make, their dollars
    escaped since Hugging Face's Markdown takes two in a paragraph for math; nothing without them."""
    keys = catalog.get("compare_figures") or []
    if not keys:
        return ""
    notes = catalog.get("compare_notes") or {}
    said = lambda key: " ".join(notes.get(key) or []).replace("$", "\\$")
    figures = "\n\n".join(f"{_picture(key, COMPARE_FIGURES.get(key) or COMPARE_FIGURES[key.rsplit('-', 1)[0]])}"
                          f"\n\n{said(key)}" for key in keys)
    return f"""## How models, operating systems and drivers compare

The board three ways: every task's passes model by model, what a pass costs, and what changes when only the operating
system does.

{figures}"""


def _partial(catalog):
    """The card's partial-credit section: how trycua's task score differs from a full pass, a row per OS and condition
    from the mean task score down to the full pass, and the task-score figures; nothing without graded trials."""
    board = {m["id"] for m in catalog["models"] if m.get("board")}
    trials = [t for t in catalog["trials"] if t["model"] in board and (t.get("grade") or {}).get("task")]
    if not trials:
        return ""
    score = lambda t: t["grade"]["task"]["score"] or 0
    rows = []
    for o in catalog["oses"]:
        for c in (c for c in catalog["conditions"] if c["id"] in ("foreground", "background")):
            got = [t for t in trials if t["os"] == o["id"] and t["condition"] == c["id"]]
            if got:
                done, passed = sum(bool(t["grade"]["task"]["result"]) for t in got), sum(bool(t["passed"]) for t in got)
                rows.append(f"| {o['name']} | {c['name'].lower()} | {len(got)} | {_pct(sum(map(score, got)) / len(got))} | "
                            f"{_pct(done / len(got))} ({done}) | **{_pct(passed / len(got))}** ({passed}) |")
    failed = [t for t in trials if not t["passed"]]
    half = sum(score(t) >= 0.5 for t in failed)
    done = sum(bool(t["grade"]["task"]["result"]) for t in failed)
    keys = [k for k in [*(catalog.get("figures") or []), *(catalog.get("driver_figures") or [])] if k.endswith("task-score")]
    figures = "\n\n".join(_picture(k, {**FIGURES, **DRIVER_FIGURES}[k]) for k in keys)
    return f"""## Partial credit: the task score

Everything above counts full passes. trycua's evaluator also gives partial credit: the **task score** is the share of a
task's weighted checks that held, from 0 to 100%, and 100% is the task done, trycua's own success. A **full pass** asks
more: the task done, through the GUI only, and in the background with the user undisturbed on all eight of trycua's
criteria. A trial can score 100% on the task and still fail, which is why task scores run well above full passes.

| OS | Condition | Trials | Mean task score | Task done | Full pass |
|---|---|---:|---:|---:|---:|
{chr(10).join(rows)}

Of the {len(failed)} trials that didn't fully pass, {half} ({_pct(half / len(failed)) if failed else "0%"}) still scored
half the task's points or more, and {done} did the whole task but left the GUI or disturbed the user.

{figures}"""


def _size(rows):
    """Hugging Face's size category for a default table of ``rows`` rows."""
    return next(f"{lo}<n<{hi}" for lo, hi, top in (("", "1K", 1e3), ("1K", "10K", 1e4), ("10K", "100K", 1e5),
                                                   ("100K", "1M", 1e6)) if rows < top).lstrip("<")


def _pct(value):
    return f"{int(100 * value + 0.5)}%"


def _gallery(catalog):
    """The card's failure gallery: each clip with what goes wrong in it, its setup, what happens and its replay;
    nothing without clips."""
    trials = {t["uid"]: t for t in catalog["trials"]}
    oses = {o["id"]: o["name"] for o in catalog["oses"]}
    drivers = {d["id"]: d.get("label") or d["name"] for d in catalog["drivers"]}
    tasks = {t["id"]: t for t in catalog["tasks"]}
    rows = []
    for g in catalog.get("gallery") or []:
        t = trials[g["uid"]]
        task = tasks.get(t["task"]) or {}
        link = _link(pd.Series(t))
        setup = (f"{oses[t['os']]} · {drivers[t['driver']]} · {t['model_name']} · {task.get('probe', t['task'])} "
                 f"{task.get('title', '')}, {t['condition']}")
        alt = f"{g['title']}: {setup}; the recording from just before the moment, ending on the trial's grade"
        rows.append(f"[![{alt}](assets/{g['gif']})]({link})\n\n<sub>**{g['title']}.** {setup}. {g['caption']} "
                    f"**▶ [Replay it]({link})**</sub>")
    if not rows:
        return ""
    return ("### What failing looks like\n\nRecorded trials at the moment they go wrong, in real time or sped up, each "
            "ending on its grade, and one clean pass for contrast.\n\n" + "\n\n".join(rows))


def _lost(count):
    return f"**{count}, incomplete**" if count else "0"


def _picture(name, alt):
    def one(variant, css):
        phone = f"{RESOLVE}/assets/figures/{name}-phone{variant}.svg"
        return (f'<picture><source media="(max-width: 480px)" srcset="{phone}">'
                f'<img class="{css}" src="assets/figures/{name}{variant}.svg" width="660" alt="{alt}"></picture>')
    return one("", "dark:hidden") + "\n" + one("-dark", "hidden dark:block")


def _mark(value):
    return "" if value is None or (isinstance(value, float) and pd.isna(value)) else ("✓" if value else "✗")


def _model(catalog, model_id):
    return next((m["name"] for m in catalog["models"] if m["id"] == model_id), model_id)


if __name__ == "__main__":
    main()
