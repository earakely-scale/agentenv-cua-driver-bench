"""export_skydive.py OUT RUN SINCE_UTC [RATE_PER_HOUR]: each graded Skydive trial of the batch (~/skydive/logs/batch.tsv
rows marked pass or fail, finished at or after SINCE_UTC) as a dataset trial folder OUT/<task>-r<run>-foreground, with
the same files export.py writes for the other drivers, and the run's manifest.json in OUT.

Skydive keeps its own steps encrypted on the computer, so there is no model trajectory to publish. trajectory.json is the
bridge's log of the trial instead: what it typed into Skydive, the review cards it answered, the "Continue." it said,
Skydive's own record of the task (its title, state and active time). timeline.json carries those bridge actions as the
calls and Skydive's end-of-task title as its text, beside the user's lane from the sentinel. A trial passes as other
drivers' do, its reward 1 and the GUI-only guard clean; there is no tool-call trajectory for the trajectory half, so
gui_only_trajectory is null. cost_usd is Skydive's active time at RATE_PER_HOUR, the share of ChatGPT Pro 200 it used."""
import csv
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from export import STATE, in_workspace, named, timeline, _epoch, _lines, _path  # noqa: E402

HOME = Path.home()
BENCH = Path(os.environ.get("BENCH", HOME / "skydive" / "bench"))
LOGS = HOME / "skydive" / "logs"
MODEL = "openai/gpt-6.1-terra"
EFFORT = os.environ.get("SKYDIVE_EFFORT", "medium")
SKYDIVE_VERSION = "26.1213.1002518"
HARNESS_VERSION = os.environ.get("SKYDIVE_HARNESS", f"ChatGPT 26.1212.21740, Skydive {SKYDIVE_VERSION}")
SYSTEM_PROMPT = (HOME / "skydive" / "bridge" / "system_prompt.txt").read_text().strip()
#: The ChatGPT window's profile button, which shows the signed-in account holder's name (x, y, w, h; its accessibility
#: frame, the same in every trial), and the inside of its avatar, whose green marks the frames that show the button.
PROFILE_BOX = (4, 958, 176, 46)
AVATAR = (14, 970, 20, 20)
STEM = re.compile(r"^macos-skydive-(?P<task>(?:cdb-g|mb-|ir-)\d\d)(?:-r\d)?-(?P<condition>foreground|background)$")
TOOLS = {"vnc_submit": "type_task", "resubmit": "press_return", "nudge": "say_continue", "stopping": "stop_skydive"}


def main():
    out, run, since = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    rate = float(sys.argv[4]) / 3600 if len(sys.argv) > 4 else None
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp())
    for f in (STATE / "document_store").glob("local.db*"):
        shutil.copy2(f, tmp / f.name)
    con = sqlite3.connect(tmp / "local.db")
    instances = {d["instance_id"]: d for d in (json.loads(doc) for (doc,) in con.execute("select doc from docs_task_instances"))}
    artifacts = {}
    for (doc,) in con.execute("select doc from docs_artifacts"):
        d = json.loads(doc)
        artifacts[(d["id"], d["version"])] = d
    rows = [r for r in csv.DictReader(open(LOGS / "batch.tsv"), delimiter="\t") if r["utc"] >= since]
    bridge = bridge_logs()
    done, computers = [], {}
    for r in rows:
        if r["result"] not in ("pass", "fail"):
            continue
        task = STEM.match(r["task"]).group("task")
        name = f"{task}-r{r['run']}-foreground"
        retries = sum(1 for x in rows if x["task"] == r["task"] and x["run"] == r["run"] and x["result"] == "harness_error")
        facts = export(instances[r["instance"]], artifacts, out / name, name, r, retries, bridge, rate)
        computers[facts["computer"]] = facts["app"]
        done.append(facts)
        print(json.dumps({"trial": name, "reward": facts["reward"], "passed": facts["passed"],
                          "active_s": facts["skydive"]["active_s"], "cost": facts["cost_usd"]}))
    manifest(out, run, done, computers, rate)


def bridge_logs():
    """The bridge's trial logs, each with its start time, whether it is a warm-up and its events."""
    logs = []
    for d in sorted((LOGS / "bridge").glob("2026*")):
        p = d / "events.jsonl"
        if not p.exists():
            continue
        ev = [json.loads(line) for line in p.read_text().splitlines() if line.strip()]
        if not ev:
            continue
        prompt = next((e.get("prompt", "") for e in ev if e.get("kind") == "prompt"), "")
        logs.append({"dir": d, "t0": ev[0]["t"], "warmup": prompt.strip() == "__skydive_warmup__",
                     "task": any(e.get("kind") == "submitted" for e in ev), "events": ev})
    return logs


def export(instance, artifacts, folder, name, row, retries, bridge, rate):
    ctx, md = instance["context"], instance["context"]["metadata"]
    stem = named(instance["task_id"])
    match = STEM.match(stem)
    task, condition = match.group("task", "condition")
    steps = {s["id"]: s for s in json.loads((BENCH / "tasks" / f"{stem}.json").read_text())}
    seed = (steps["env"].get("env_params", {}).get("app_settings", {}).get("benchlab") or {}).get("seed")
    folder.mkdir(parents=True, exist_ok=True)

    # the bridge's logs of this trial: the warm-up and the task, inside the trial's window
    end = datetime.strptime(row["utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    begin = end - float(row["seconds"] or 0) - 5
    mine = [b for b in bridge if begin <= b["t0"] <= end]
    warm = next((b for b in mine if b["warmup"]), None)
    run = next((b for b in reversed(mine) if b["task"]), None)
    ev = run["events"] if run else []
    record = next((e.get("record") for e in reversed(ev) if e.get("kind") in ("task_ended", "task")), None) or {}
    fin = next((e for e in ev if e.get("kind") == "finished"), {})
    answer = next((e.get("answer") for e in ev if e.get("kind") == "end"), None)
    # a list of events, as other drivers' trajectories are: the run's facts first, then the bridge's log
    trajectory = [{"type": "skydive.meta", "format": "skydive-bridge", "agent": "skydive", "model": MODEL,
                   "effort": EFFORT, "note": "Skydive's own steps are encrypted on the computer; this is the bridge's "
                                             "log of the trial.", "skydive_task": record, "answer": answer}]
    trajectory += [{"type": "skydive.bridge", "phase": "warmup", **strip(e)} for e in (warm["events"] if warm else [])]
    trajectory += [{"type": "skydive.bridge", "phase": "task", **strip(e)} for e in ev]
    (folder / "trajectory.json").write_text(json.dumps(trajectory, indent=1))

    # the trial's snapshot: the sentinel's files and the task app's workspace
    snapshot = md.get("env_snapshotted_universes", {}).get("snapshot")
    workspace_app = None
    if snapshot:
        for (aid, _version), doc in artifacts.items():
            if not aid.startswith(snapshot["id"] + "-") or doc.get("type") != "environment":
                continue
            app = doc["environment_name"]
            for rel, ref in doc.get("file_artifact_refs", {}).items():
                source = _path(artifacts[(ref["id"], ref["version"])]["object_url"])
                if app == "bench-sentinel":
                    shutil.copy(source, folder / Path(rel).name)
                elif in_workspace(rel):
                    workspace_app = app
                    target = folder / "workspace" / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(source, target)

    # the recording, its segments joined
    recording = md["computer_recordings"]["trial"]
    namespace = _path(recording["namespace"])
    rec = json.loads((namespace / "manifest.json").read_text())
    (folder / "manifest.json").write_text(json.dumps(rec, indent=1))
    join(namespace, rec["segments"], folder / "recording.mp4")
    masked = mask(folder / "recording.mp4")

    verifications = md.get("verifications", {})
    (folder / "grade.json").write_text(json.dumps(verifications, indent=1))
    start, stop = _epoch(rec["started_at"]), _epoch(rec["ended_at"])
    track = timeline([], _lines(folder / "sentinel.jsonl"), start, stop, md.get("script_results", {}))
    track["calls"], track["texts"] = bridge_track(ev, start, record)
    (folder / "timeline.json").write_text(json.dumps(track, indent=1))
    (folder / "attempts.json").write_text(json.dumps({"harness_errors": {"rate": 0, "server": 0, "setup": retries}}))

    graded = verifications.get("grade", {})
    grade = {r["id"]: r for r in (graded.get("extracted_files") or {}).get("/grade/result.json", {}).get("results")
             or graded.get("results", [])}
    reward = graded.get("score")
    active = fin.get("skydive_s")
    if active is None and fin.get("timed_out"):
        active = fin.get("seconds")
    facts = {
        "trial_id": name, "task": task, "task_file": stem,
        "probe": task.upper() if not task.startswith("cdb") else "CDB-" + task.split("-")[1].upper(),
        "condition": condition, "run_index": int(row["run"]), "seed": seed,
        "prompt": steps["task"]["prompt"], "system_prompt": SYSTEM_PROMPT,
        "max_turns": steps["task"].get("max_turns"), "timeout_s": steps["task"].get("timeout_seconds"),
        "os": "macos", "driver": "skydive", "computer": named(ctx["deployed_envs"][0]["env_id"]), "settings": [],
        "app": workspace_app, "model": MODEL, "harness": "skydive", "harness_version": HARNESS_VERSION,
        "effort": EFFORT, "framework_version": metadata.version("agentenv-framework"),
        "bench_commit": git_head(), "trycua_commit": tomllib.loads((BENCH / "taskpack.lock.toml").read_text())["commit"],
        "started_at": rec["started_at"], "ended_at": rec["ended_at"], "status": instance.get("status"),
        "steps": instance.get("completed_steps"),
        "agent_error": ("timed out at 360 s: the bridge stopped Skydive" if fin.get("timed_out") else
                        answer if answer and "bridge error" in answer else None),
        "cost_usd": round(active * rate, 4) if rate and active is not None else None, "cost_from_calls": False,
        "cost_usd_reported": None, "tokens": {}, "num_turns": None, "duration_s": active, "model_calls": None,
        "tool_calls": None, "tool_errors": None, "reward": reward,
        "passed": reward == 1.0 and (grade.get("gui_only") or {}).get("result") is True,
        "grade": grade, "gui_only_trajectory": None,
        "skydive": {"active_s": active, "task_title": record.get("title"), "task_state": record.get("state"),
                    "task_reason": record.get("reason"), "timed_out": bool(fin.get("timed_out")),
                    "typing_s": next((e.get("typing_seconds") for e in ev if e.get("kind") == "vnc_submit"), None),
                    "resubmits": sum(e.get("kind") == "resubmit" for e in ev),
                    "approvals": sum(e.get("kind") == "card" and str(e.get("pressed", "")).lower().startswith("approve") for e in ev),
                    "dismissals": sum(e.get("kind") == "card" and str(e.get("pressed", "")).lower().startswith("dismiss") for e in ev),
                    "nudges": sum(e.get("kind") == "nudge" for e in ev), "bridge_log": run["dir"].name if run else None,
                    "recording_masked_s": masked},
    }
    (folder / "trial.json").write_text(json.dumps(facts, indent=1))
    return facts


def join(namespace, segments, out):
    """The segments as one recording on the wall clock, without re-encoding. The VM's recorder writes a frame when the
    screen changes, and a segment's file ends at its last change, while the segment runs on, the screen still, until
    the next begins; joined end to end, a trial's video came out 8 to 25% shorter than the trial, and the timeline,
    which is on the wall clock, ran ahead of it. Each segment is given the time it spans, from its start to the next
    segment's start (the last to its end), so its last frame holds until the next begins and the video lasts as long
    as the trial did, to a tenth of a second."""
    lines = []
    for i, s in enumerate(segments):
        end = segments[i + 1]["started_at"] if i + 1 < len(segments) else s["ended_at"]
        lines.append(f"file '{namespace / s['path']}'\nduration {_epoch(end) - _epoch(s['started_at']):.6f}\n")
    with tempfile.TemporaryDirectory() as tmp:
        listing = Path(tmp) / "segments.txt"
        listing.write_text("".join(lines))
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i",
                        str(listing), "-c", "copy", "-movflags", "+faststart", str(out)], check=True)


def profile_frames(video):
    """Each frame's time, and whether it shows the ChatGPT window's profile button (its avatar's green)."""
    x, y, w, h = AVATAR
    times = [float(t.split(",")[0]) for t in subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "frame=best_effort_timestamp_time", "-of",
         "csv=p=0", str(video)], capture_output=True, text=True, check=True).stdout.split()]
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(video), "-vf", f"crop={w}:{h}:{x}:{y}",
                          "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    size = w * h * 3
    assert len(raw) == size * len(times), (video, len(raw) / size, len(times))
    corners = [3 * (r * w + c) for r in (0, 1, h - 2, h - 1) for c in (0, 1, w - 2, w - 1)]
    shown = []
    for i in range(len(times)):
        px = raw[i * size:(i + 1) * size]
        # the avatar's green (about #2fca71; the wallpaper's sea is as green but as blue), on the sidebar's near-white
        green = sum(1 for j in range(0, size, 3) if px[j + 1] > 170 and px[j] < 120 and px[j + 1] - px[j + 2] > 50)
        light = sum(1 for j in corners if min(px[j:j + 3]) > 225)
        shown.append(green >= 25 and light >= 12)
    return times, shown


def mask(video, pad=1.5):
    """The recording with the ChatGPT window's profile button covered wherever it shows, and some time either side, so
    the account holder's name isn't published; the seconds covered. Re-encoded close to losslessly (x264 CRF 15), the
    frames' own times kept."""
    times, shown = profile_frames(video)
    spans = []
    for i, on in enumerate(shown):
        if on:
            a, b = times[i] - pad, (times[i + 1] if i + 1 < len(times) else times[i] + 1) + pad
            if spans and a <= spans[-1][1]:
                spans[-1][1] = max(spans[-1][1], b)
            else:
                spans.append([max(0.0, a), b])
    if not spans:
        return 0.0
    x, y, w, h = PROFILE_BOX
    when = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in spans)
    tmp = video.with_suffix(".masked.mp4")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(video), "-vf",
                    f"drawbox=x={x}:y={y}:w={w}:h={h}:color=0xFAFAFA@1:t=fill:enable='{when}'", "-fps_mode",
                    "passthrough", "-c:v", "libx264", "-preset", "slow", "-tune", "stillimage", "-crf", "15",
                    "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", str(tmp)], check=True)
    left = sum(profile_frames(tmp)[1])
    if left:
        raise SystemExit(f"{video}: the profile button still shows in {left} frames after masking")
    tmp.replace(video)
    return round(sum(b - a for a, b in spans), 1)


def bridge_track(ev, start, record):
    """The bridge's actions as the timeline's calls, on the recording's clock, and Skydive's end-of-task title as its
    text."""
    calls, texts = [], []
    for e in ev:
        kind = e.get("kind")
        if kind == "vnc_submit":
            t1 = e["t"] - start
            calls.append(call(len(calls), "type_task", t1 - (e.get("typing_seconds") or 0), t1,
                              {"framebuffer": e.get("framebuffer"), "clicked": e.get("clicked")}))
        elif kind == "card":
            pressed = str(e.get("pressed", "")).split()[0].lower()
            calls.append(call(len(calls), f"{pressed}_card", e["t"] - start, e["t"] - start,
                              {"buttons": e.get("buttons"), "how": e.get("how")}))
        elif kind in TOOLS and kind != "vnc_submit":
            calls.append(call(len(calls), TOOLS[kind], e["t"] - start, e["t"] - start, {}))
        elif kind == "task_ended":
            texts.append({"t": e["t"] - start, "turn": None,
                          "text": f"Skydive ended its task: {record.get('title') or ''} ({record.get('state')}, "
                                  f"{record.get('reason')})"})
    return calls, texts


def call(i, tool, t0, t1, data):
    return {"i": i, "id": f"bridge:{i}", "turn": None, "t0": t0, "t1": t1, "tool": tool, "server": "skydive-bridge",
            "input": data, "error": False, "result": None, "image": False}


def strip(e):
    return {k: v for k, v in e.items() if k not in ("text",) or e.get("kind") != "call"}


def git_head():
    r = subprocess.run(["git", "-C", str(BENCH), "rev-parse", "HEAD"], capture_output=True, text=True)
    return r.stdout.strip() or None


def manifest(out, run, done, computers, rate):
    lock = tomllib.loads((BENCH / "taskpack.lock.toml").read_text())
    doc = {"run": run, "os": "macos", "trials": len(done), "settings": [],
           "task_pack": {k: lock.get(k) for k in ("repo", "commit", "sha256") if k in lock},
           "bench": {"commit": git_head()},
           "framework": {"agentenv-framework": metadata.version("agentenv-framework")},
           "model": MODEL, "harness": {"name": "skydive", "effort": EFFORT, "versions": [HARNESS_VERSION]},
           "agents": ["skydive"], "builtin_tools": [],
           "computers": {c: {"computer": "macos-26-skydive", "driver": "skydive", "driver_version": SKYDIVE_VERSION,
                             "display": {"width": 1920, "height": 1080},
                             "apps": [a, "bench-sentinel"]} for c, a in sorted(computers.items())},
           "skydive": {"plan": "ChatGPT Pro 200", "custom_instructions": SYSTEM_PROMPT, "reasoning": EFFORT,
                       "cursor_speed": "fast", "cost_per_hour_usd": round(rate * 3600, 2) if rate else None,
                       "bridge": "the task typed into Skydive's bar over the VM's VNC keyboard; review cards answered "
                                 "Approve, else Dismiss; 'Continue.' after 40 s idle following a card, at most twice; "
                                 "the trial ends on Skydive's own task state, or at 360 s",
                       "recordings": "each trial's segments joined on the wall clock, each held until the next "
                                     "begins; the ChatGPT window's profile button, which shows the account holder's "
                                     "name, is covered wherever it shows (re-encoded at x264 CRF 15)"}}
    (out / "manifest.json").write_text(json.dumps(doc, indent=1))


if __name__ == "__main__":
    main()
