#!/usr/bin/env python3
"""Skydive bridge: the A2A endpoint a Skydive trial's ``deploy_human_agent`` step registers and its ``prompt_agent``
step prompts. It runs each prompt through OpenAI's Skydive in the ChatGPT app on the trial's own macOS computer and
answers with what Skydive said, so a trial runs end to end with no person in it.

It acts on the computer only through the computer's own cua-driver MCP server, the driver the bench's other agents
use, reached at the relay agent-env's lume provider keeps for the deploy's VM (its state's port for 18765). What it
does there is the harness, not the agent: start a Skydive session, type the prompt into it, then only watch until
Skydive finishes or its time is up, and stop it then. Every call and every snapshot is logged per task.

    python skydive_bridge.py serve [--port 8799]     # the A2A endpoint
    python skydive_bridge.py inspect [--vm NAME]     # dump ChatGPT's windows (tree + screenshot) on a deploy
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import re
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

HERE = Path(__file__).resolve().parent
STATE = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local" / "state"))) / "agent-env" / "lume"
LOGS = Path(os.environ.get("SKYDIVE_LOGS", str(Path.home() / "skydive" / "logs" / "bridge")))
DRIVER_PORT = "18765"
CHATGPT = "com.openai.chat"
#: How long Skydive gets: under prompt_agent's 360 s, so the bridge stops it and answers before the step times out.
TIME_LIMIT_S = float(os.environ.get("SKYDIVE_TIME_LIMIT_S", "360"))
POLL_S = float(os.environ.get("SKYDIVE_POLL_S", "4"))
#: How long Skydive's windows hold still, after changing, before its task counts as finished.
SETTLE_S = float(os.environ.get("SKYDIVE_SETTLE_S", "30"))
SUBMIT_RETRIES = int(os.environ.get("SKYDIVE_SUBMIT_RETRIES", "3"))
#: Skydive's newest task in its own store, read in the VM: the task's request, state ("active" while it works), reason
#: and activation times.
TASK_QUERY = ("bash -c 'sqlite3 -readonly ~/Library/Application\\ Support/com.openai.sky.dive/Tasks/*/primary.sqlite3 "
              "\"select cast(record as text) from tasks order by id desc limit 5\"'")
#: A fixed preamble typed before each task; empty, since each Skydive task file carries its own system prompt.
SYSTEM_PROMPT = os.environ.get("SKYDIVE_PREAMBLE", "")
#: v3: the bench's system prompt lives in Skydive's Custom instructions (set by the prep), not in the task text; the
#: task keeps its line breaks; Skydive's review cards are answered as the bench pre-approves; ChatGPT's window is
#: hidden and notification banners cleared before the task.
V3 = os.environ.get("SKYDIVE_V3", "1") == "1"
BENCH_SYSTEM = (Path(__file__).resolve().parent / "system_prompt.txt").read_text().strip() \
    if (Path(__file__).resolve().parent / "system_prompt.txt").exists() else ""
APPROVE = re.compile(r"^approve\b", re.I)
#: After a review card, Skydive can pause its task and wait to be told to go on; the bridge then says "Continue."
#: (at most NUDGE_MAX times a trial) once Skydive has been idle NUDGE_IDLE_S.
NUDGE_IDLE_S = float(os.environ.get("SKYDIVE_NUDGE_IDLE_S", "40"))
NUDGE_MAX = int(os.environ.get("SKYDIVE_NUDGE_MAX", "2"))
#: Notifications delivered so far (macOS's "can run in the background" alerts, which stay until dismissed) removed
#: from the user's notification store, then its services restarted so no banner is shown again.
CLEAR_BANNERS = ("bash -c 'sqlite3 ~/Library/Group\\ Containers/group.com.apple.usernoted/db2/db "
                 "\"delete from record;\"; killall usernoted NotificationCenter 2>/dev/null; true'")
DISMISS = re.compile(r"^dismiss\b", re.I)


# ---------------------------------------------------------------------------------------------------------------- VM
def _alive(pid: Any) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def deploy_driver_url(vm: Optional[str] = None) -> tuple[str, str]:
    """The running deploy VM (a clone, not a composed computer or base) and its driver's MCP URL on this Mac."""
    found = []
    for folder in STATE.glob("*"):
        name = folder.name
        if vm and name != vm:
            continue
        if not vm and (not name.startswith("agentenv-") or name.startswith(("agentenv-computer-", "agentenv-base-"))):
            continue
        for path in folder.glob("*.json"):
            try:
                state = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(state, dict) and DRIVER_PORT in (state.get("ports") or {}) and _alive(state.get("run")):
                found.append((path.stat().st_mtime, name, state["ports"][DRIVER_PORT]))
    if not found:
        raise RuntimeError(f"no running deploy VM with a driver port under {STATE}")
    _, name, local = max(found)
    return name, f"http://127.0.0.1:{local}/mcp"


# ------------------------------------------------------------------------------------------------------------ driver
class Driver:
    """cua-driver's MCP tools on the deploy's computer, every call logged."""

    def __init__(self, session: ClientSession, log: "Log"):
        self.session, self.log = session, log
        #: cua-driver's lifecycle session for this connection: a label is single use, so each connection takes its own
        self.label = f"skydive-{uuid.uuid4().hex[:10]}"

    async def call(self, tool: str, **args: Any) -> dict:
        args.setdefault("session", self.label)
        started = time.time()
        result = await self.session.call_tool(tool, args)
        texts, images = [], []
        for part in result.content or []:
            if getattr(part, "type", "") == "text":
                texts.append(part.text)
            elif getattr(part, "type", "") == "image":
                images.append((part.mimeType, part.data))
        out = {"text": "\n".join(texts), "structured": getattr(result, "structuredContent", None),
               "error": bool(getattr(result, "isError", False)), "images": images}
        self.log.write("call", tool=tool, args={k: v for k, v in args.items() if k != "text"} | (
            {"text_len": len(args["text"])} if "text" in args else {}), seconds=round(time.time() - started, 2),
            error=out["error"], text=out["text"][:4000], structured=out["structured"])
        return out


class Log:
    def __init__(self, name: str):
        self.dir = LOGS / name
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "events.jsonl"
        self.n = 0

    def write(self, kind: str, **fields: Any) -> None:
        with open(self.path, "a") as f:
            f.write(json.dumps({"t": time.time(), "kind": kind, **fields}, default=str) + "\n")

    def image(self, label: str, mime: str, data: str) -> str:
        self.n += 1
        path = self.dir / f"{self.n:03d}-{re.sub(r'[^A-Za-z0-9_.-]', '_', label)}.{'png' if 'png' in mime else 'jpg'}"
        path.write_bytes(base64.b64decode(data))
        return path.name


# ------------------------------------------------------------------------------------------------------------- VNC
#: Skydive takes a task only from real input (it ignores synthesized key events, as its own actions are), so the task
#: is typed as a user would, through the trial VM's own VNC server, which Lume runs for the Skydive arm (see
#: ~/skydive/bin/lume): its input reaches macOS as the VM's USB keyboard and pointer.
import socket
import struct
import subprocess

SHIFTED = '~!@#$%^&*()_+{}|:"<>?'
KEYSYM = {"return": 0xFF0D, "shift": 0xFFE1, "backspace": 0xFF08}


def _recv(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("VNC server closed the connection")
        buf += chunk
    return buf


def vnc_address(vm: str) -> tuple[str, int, str]:
    out = subprocess.run([LUME, "get", vm, "--format", "json"], capture_output=True, text=True, timeout=60).stdout
    try:
        info = json.loads(out)
        info = info[0] if isinstance(info, list) else info
        url = info.get("vncUrl") or ""
    except (ValueError, IndexError, AttributeError):
        url = ""
    m = re.match(r"vnc://:([^@]*)@([^:/]+):(\d+)", url)
    if not m:
        raise RuntimeError(f"{vm} has no VNC server (vncUrl {url!r})")
    return m.group(2), int(m.group(3)), m.group(1)


class VNC:
    """A minimal RFB 3.8 client: pointer clicks and key presses, nothing read back but the screen size."""

    def __init__(self, host: str, port: int, password: str):
        sock = self.sock = socket.create_connection((host, port), 15)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # each key is a few tiny packets: no Nagle delay
        _recv(sock, 12)
        sock.sendall(b"RFB 003.008\n")
        types = _recv(sock, _recv(sock, 1)[0])
        if 2 in types:
            sock.sendall(b"\x02")
            key = bytes(int(f"{b:08b}"[::-1], 2) for b in (password.encode() + b"\0" * 8)[:8])
            sock.sendall(subprocess.run(["/usr/bin/openssl", "enc", "-des-ecb", "-K", key.hex(), "-nopad", "-nosalt"],
                                        input=_recv(sock, 16), capture_output=True, check=True).stdout[:16])
        else:
            sock.sendall(b"\x01")
        if struct.unpack(">I", _recv(sock, 4))[0] != 0:
            raise ConnectionError("VNC auth failed")
        sock.sendall(b"\x01")
        self.w, self.h = struct.unpack(">HH", _recv(sock, 4))
        _recv(sock, 16)
        _recv(sock, struct.unpack(">I", _recv(sock, 4))[0])
        # the pseudo-encodings Apple's VNC server expects a client to take (it aborts the VM otherwise)
        sock.sendall(struct.pack(">BxHiiii", 2, 4, 0, -223, -308, -239))

    def click(self, x: int, y: int) -> None:
        for mask in (0, 1, 0):
            self.sock.sendall(struct.pack(">BBHH", 5, mask, x, y))
            time.sleep(0.08)

    def key(self, sym: int, shift: bool = False) -> None:
        if shift:
            self.sock.sendall(struct.pack(">BBxxI", 4, 1, KEYSYM["shift"]))
        self.sock.sendall(struct.pack(">BBxxI", 4, 1, sym))
        self.sock.sendall(struct.pack(">BBxxI", 4, 0, sym))
        if shift:
            self.sock.sendall(struct.pack(">BBxxI", 4, 0, KEYSYM["shift"]))

    def type(self, text: str, chunk: int = 6, pause: float = 0.02) -> None:
        """Typed as the VM's keyboard: each character's key events in one write, a short pause every ``chunk``."""
        for i, ch in enumerate(text):
            if ch == "\n":  # a line break in Skydive's composer; Return alone would send the task
                events = [(1, KEYSYM["shift"]), (1, KEYSYM["return"]), (0, KEYSYM["return"]), (0, KEYSYM["shift"])]
            else:
                sym, shift = ord(ch), ch.isupper() or ch in SHIFTED
                events = ([(1, KEYSYM["shift"])] if shift else []) + [(1, sym), (0, sym)] + ([(0, KEYSYM["shift"])] if shift else [])
            self.sock.sendall(b"".join(struct.pack(">BBxxI", 4, down, sym) for down, sym in events))
            if i % chunk == chunk - 1:
                time.sleep(pause)

    def close(self) -> None:
        self.sock.close()


def vnc_submit(vm: str, point: tuple[float, float], screen_w: float, text: str) -> dict:
    """``text`` typed into the control at ``point`` (screen points) and submitted with Return, over the VM's VNC."""
    host, port, password = vnc_address(vm)
    v = VNC(host, port, password)
    try:
        scale = v.w / screen_w if screen_w else 1.0
        x, y = round(point[0] * scale), round(point[1] * scale)
        v.click(x, y)
        time.sleep(0.6)
        v.type(text)
        time.sleep(0.4)
        v.key(KEYSYM["return"])
        time.sleep(0.3)
        return {"vnc": f"{host}:{port}", "framebuffer": [v.w, v.h], "scale": scale, "clicked": [x, y]}
    finally:
        v.close()


def vnc_click(vm: str, point: tuple[float, float], screen_w: float) -> None:
    """A real click at ``point`` (screen points) over the VM's VNC."""
    host, port, password = vnc_address(vm)
    v = VNC(host, port, password)
    try:
        scale = v.w / screen_w if screen_w else 1.0
        v.click(round(point[0] * scale), round(point[1] * scale))
        time.sleep(0.2)
    finally:
        v.close()


def vnc_return(vm: str) -> None:
    """Return pressed once more over the VM's VNC, into whatever holds the focus (Skydive's composer, its caret still at
    the end of the task it didn't take)."""
    host, port, password = vnc_address(vm)
    v = VNC(host, port, password)
    try:
        v.key(KEYSYM["return"])
        time.sleep(0.3)
    finally:
        v.close()


# ----------------------------------------------------------------------------------------------------------- inspect
async def inspect(vm: Optional[str], label: str) -> None:
    name, url = deploy_driver_url(vm)
    log = Log(f"inspect-{label}-{time.strftime('%H%M%S')}")
    log.write("deploy", vm=name, url=url)
    async with streamablehttp_client(url, timeout=60, sse_read_timeout=600) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            d = Driver(session, log)
            apps = await d.call("list_apps")
            print(apps["text"][:3000])
            windows = await d.call("list_windows", on_screen_only=False)
            print(windows["text"][:6000])
            for w in _windows(windows):
                if w.get("bundle_id") == CHATGPT or "ChatGPT" in str(w.get("app_name", "")) or \
                        "skydive" in json.dumps(w).lower():
                    st = await d.call("get_window_state", pid=w["pid"], window_id=w["window_id"],
                                      include_screenshot=True, max_image_dimension=1280)
                    for mime, data in st["images"]:
                        print("screenshot", log.image(f"w{w['window_id']}", mime, data))
                    print(f"--- window {w}\n{st['text'][:12000]}")
    print("logs:", log.dir)


def _windows(listing: dict) -> list[dict]:
    s = listing.get("structured")
    if isinstance(s, dict):
        for key in ("windows", "result", "items"):
            if isinstance(s.get(key), list):
                return s[key]
    if isinstance(s, list):
        return s
    try:
        data = json.loads(listing["text"])
        return data.get("windows", data) if isinstance(data, dict) else data
    except (ValueError, KeyError):
        return []


# ------------------------------------------------------------------------------------------------------------ trials
class Trial:
    """One A2A task: Skydive given the prompt, watched until it finishes or its time is up."""

    def __init__(self, task_id: str, context_id: str, prompt: str):
        self.id, self.context_id, self.prompt = task_id, context_id, prompt
        self.state, self.answer, self.cancel = "working", "", threading.Event()
        self.log = Log(f"{time.strftime('%Y%m%d-%H%M%S')}-{task_id[:8]}")
        self.log.write("prompt", prompt=prompt)

    def a2a(self) -> dict:
        status: dict[str, Any] = {"state": self.state, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        if self.state != "working":
            status["message"] = {"kind": "message", "role": "agent", "messageId": f"{self.id}-final",
                                 "parts": [{"kind": "text", "text": self.answer}], "contextId": self.context_id}
        return {"kind": "task", "id": self.id, "contextId": self.context_id, "status": status}

    def run(self) -> None:
        try:
            self.answer = asyncio.run(run_skydive(self))
            self.state = "canceled" if self.cancel.is_set() else "completed"
        except Exception as e:  # the trial's answer says what went wrong; the grade decides the rest
            self.log.write("error", error=repr(e), trace=traceback.format_exc())
            self.answer, self.state = f"BLOCKED bridge error: {type(e).__name__}: {e}", "failed"
        self.log.write("end", state=self.state, answer=self.answer)


SKYDIVE = "com.openai.sky.dive"
CHATGPT_APP = "com.openai.codex"
FIELD_LABEL = re.compile(r"control computer", re.I)
STOP_LABEL = re.compile(r"\bstop\b", re.I)
OPEN_SKYDIVE = re.compile(r"open skydive", re.I)
#: Skydive's own review pause, which the bench pre-approves: buttons the bridge presses if one waits on it.
REVIEW = re.compile(r"^(continue|allow|approve|confirm|proceed|send|run|ok)$", re.I)
BAR_WAIT_S = float(os.environ.get("SKYDIVE_BAR_WAIT_S", "420"))
PRESS_EVERY_S = float(os.environ.get("SKYDIVE_PRESS_EVERY_S", "40"))
#: lume, through the wrapper that lets it reach a VM from this process (see ~/skydive/bin/disclaim.py), and the prep
#: script it runs in a trial's computer; the computers prepared so far.
LUME = os.environ.get("SKYDIVE_LUME", str(Path.home() / "skydive" / "bin" / "lume"))
PREP = HERE / "skydive_prep.sh"
PREPARED: set[str] = set()
#: The prompt a task's warm-up step sends: the bridge brings Skydive's bar up and answers READY, running no task.
WARMUP = "__skydive_warmup__"


def typed_prompt(prompt: str) -> str:
    """v3: the task as the bench wrote it, line breaks kept (typed as Shift+Return), without the bench's system prompt,
    which Skydive has as its Custom instructions. Before v3: system prompt and task joined into one line."""
    if V3:
        text = prompt.strip()
        if BENCH_SYSTEM and text.startswith(BENCH_SYSTEM):
            text = text[len(BENCH_SYSTEM):].strip()
        return re.sub(r"\n{3,}", "\n\n", "\n".join(line.rstrip() for line in text.splitlines()))
    text = (SYSTEM_PROMPT + "\n\n" + prompt) if SYSTEM_PROMPT else prompt
    lines = [line.strip() for line in text.strip().splitlines()]
    out = []
    for line in lines:
        if not line:
            continue
        out.append(line)
    return " ".join(out)


def _apps(listing: dict) -> list[dict]:
    s = listing.get("structured")
    if isinstance(s, dict):
        for key in ("apps", "result", "items"):
            if isinstance(s.get(key), list):
                return s[key]
    try:
        data = json.loads(listing["text"])
        return data.get("apps", data) if isinstance(data, dict) else data
    except (ValueError, KeyError):
        return []


def _elements(state: dict) -> tuple[list[dict], Optional[str]]:
    s = state.get("structured") or {}
    if isinstance(s, dict):
        return list(s.get("elements") or []), s.get("snapshot_id")
    return [], None


def _label(e: dict) -> str:
    return " ".join(str(e.get(k) or "") for k in ("label", "title", "description", "placeholder", "help")).strip()


class Skydive:
    """Skydive's bar on the trial's computer, through cua-driver."""

    def __init__(self, d: Driver, trial: "Trial", vm: Optional[str] = None):
        self.d, self.trial, self.vm = d, trial, vm
        self.pid: Optional[int] = None
        self.card_presses: dict[str, int] = {}
        self.last_card_t: Optional[float] = None
        self.field_point: Optional[tuple[float, float]] = None
        self.screen_w: float = 1920

    async def pid_of(self, bundle: str) -> Optional[int]:
        for app in _apps(await self.d.call("list_apps")):
            if app.get("bundle_id") == bundle and app.get("running") and app.get("pid"):
                return int(app["pid"])
        return None

    async def windows(self, pid: int) -> list[dict]:
        return _windows(await self.d.call("list_windows", pid=pid))

    async def state(self, pid: int, window_id: int, shot: str = "") -> tuple[list[dict], dict]:
        st = await self.d.call("get_window_state", pid=pid, window_id=window_id, tree_format="elements",
                               include_screenshot=bool(shot), max_elements=400)
        for mime, data in st["images"]:
            self.trial.log.image(shot or f"w{window_id}", mime, data)
        return _elements(st)[0], st

    async def bar(self) -> Optional[tuple[int, int, list[dict]]]:
        """Skydive's bar window and its elements, when it shows its text field."""
        pid = await self.pid_of(SKYDIVE)
        if pid is None:
            return None
        self.pid = pid
        for w in await self.windows(pid):
            elements, _ = await self.state(pid, int(w["window_id"]))
            if any(FIELD_LABEL.search(_label(e)) or FIELD_LABEL.search(str(e.get("value") or "")) for e in elements):
                return pid, int(w["window_id"]), elements
            if "launcher" in str(w.get("title", "")).lower() and any(
                    re.search(r"text(field|area)", str(e.get("role", "")), re.I) for e in elements):
                return pid, int(w["window_id"]), elements
        return None

    async def prepare(self) -> None:
        """ChatGPT moved onto a RAM disk in the trial's computer, once per computer (``skydive_prep.sh``): Skydive's
        launch handshake checks the signature of the ChatGPT app that launched it, reading all 1.5 GB of it uncached,
        which takes 20 s to minutes on these VMs' disks and outlasts ChatGPT's 5 s handshake every time; from RAM it
        takes a moment. It runs over lume ssh, before the sentinel is armed."""
        if not self.vm or self.vm in PREPARED:
            return
        started = time.time()
        proc = await asyncio.create_subprocess_exec(
            LUME, "ssh", self.vm, "--timeout", "400", PREP.read_text(),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        out, _ = await proc.communicate()
        lines = [l for l in out.decode(errors="replace").splitlines() if "skydive-prep" in l or "rror" in l]
        self.trial.log.write("prepare", vm=self.vm, rc=proc.returncode, seconds=round(time.time() - started, 1),
                             lines=lines[-12:])
        if proc.returncode != 0 or not any("ready:" in l for l in lines):
            raise RuntimeError(f"Skydive prep failed on {self.vm} (rc {proc.returncode}): {lines[-3:]}")
        PREPARED.add(self.vm)
        await self.desktop("after-prep")

    async def signature(self, pid: int) -> list[tuple[str, str, str, str]]:
        """Every element of Skydive's windows, as (window, role, label, value)."""
        out = []
        for w in await self.windows(pid):
            elements, _ = await self.state(pid, int(w["window_id"]))
            out += [(str(w.get("title")), str(e.get("role")), _label(e), str(e.get("value") or ""))
                    for e in elements if e.get("role") != "AXWindow"]
        return out

    async def task_record(self) -> Optional[list]:
        """Skydive's newest tasks (up to five, newest first) as its own store records them (request, state, reason, activated, deactivated), read
        over lume ssh; None when the store can't be read."""
        if not self.vm:
            return None
        try:
            proc = await asyncio.create_subprocess_exec(
                LUME, "ssh", self.vm, "--timeout", "20", TASK_QUERY,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            out, _ = await asyncio.wait_for(proc.communicate(), 30)
        except (asyncio.TimeoutError, OSError):
            return None
        records = []
        for line in out.decode(errors="replace").splitlines():
            line = line.strip()
            if line.startswith("{"):
                try:
                    records.append(json.loads(line))
                except ValueError:
                    pass
        return records or None

    async def cards(self, pid: int, screen_w: float = 1920) -> int:
        """Skydive's review and notice cards answered the way the bench pre-approves every action: Approve where a card
        offers it, else Dismiss (a denial, a usage notice). A card still there after two presses gets a real click."""
        pressed = 0
        for w in await self.windows(pid):
            elements, _ = await self.state(pid, int(w["window_id"]))
            buttons = [e for e in elements if "button" in str(e.get("role", "")).lower() and e.get("element_token")]
            pick = [e for e in buttons if APPROVE.search(_label(e))] or [e for e in buttons if DISMISS.search(_label(e))]
            if not pick:
                continue
            e = pick[0]
            key = f'{w.get("window_id")}:{_label(e)}'
            self.card_presses[key] = self.card_presses.get(key, 0) + 1
            frame = e.get("frame") or {}
            if self.card_presses[key] > 2 and frame and self.vm:
                await asyncio.to_thread(vnc_click, self.vm, (frame.get("x", 0) + frame.get("w", 0) / 2,
                                                             frame.get("y", 0) + frame.get("h", 0) / 2), screen_w)
                how = "vnc"
            else:
                r = await self.d.call("click", element_token=e["element_token"])
                how = "ax" + (" error" if r.get("error") else "")
            self.trial.log.write("card", pressed=_label(e), how=how, times=self.card_presses[key],
                                 buttons=[_label(x) for x in buttons])
            pressed += 1
            self.last_card_t = time.time()
        return pressed

    async def hide_chatgpt(self) -> None:
        """ChatGPT's own window out of the way before the task (its app menu's Hide ChatGPT), as a user would have it."""
        pid = await self.pid_of(CHATGPT_APP)
        if pid is None:
            return
        wins = [w for w in await self.windows(pid) if w.get("window_id")]
        if not wins:
            return
        r = await self.d.call("invoke_menu", pid=pid, window_id=int(wins[0]["window_id"]), path=["ChatGPT", "Hide ChatGPT"])
        if r.get("error"):
            r = await self.d.call("hotkey", pid=pid, keys=["cmd", "h"])
        self.trial.log.write("hide_chatgpt", error=r.get("error"), text=str(r.get("text"))[:200])

    async def clear_banners(self) -> None:
        """Notification banners (Skydive's "can run in the background", Chrome's) cleared from the top-right corner."""
        if not self.vm:
            return
        proc = await asyncio.create_subprocess_exec(LUME, "ssh", self.vm, "--timeout", "20", CLEAR_BANNERS,
                                                    stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), 30)
        except asyncio.TimeoutError:
            out = b"timeout"
        self.trial.log.write("clear_banners", rc=proc.returncode, out=out.decode(errors="replace")[-200:])

    async def holds(self, pid: int, text: str) -> bool:
        """Whether Skydive's composer still holds ``text``: the task typed but not taken."""
        head = " ".join(text.split())[:40]
        return any("textarea" in role.lower() and " ".join(value.split())[:40] == head
                   for _w, role, _label, value in await self.signature(pid))

    async def stop_button(self, pid: int) -> Optional[str]:
        for w in await self.windows(pid):
            elements, _ = await self.state(pid, int(w["window_id"]))
            for e in elements:
                if STOP_LABEL.search(_label(e)) and "button" in str(e.get("role", "")).lower() and e.get("element_token"):
                    return e["element_token"]
        return None

    async def close_session(self, pid: int) -> None:
        """Skydive's session ended (its "Stop and hide composer" pressed), best effort."""
        try:
            for w in await self.windows(pid):
                elements, _ = await self.state(pid, int(w["window_id"]))
                for e in elements:
                    if re.search(r"stop and hide", _label(e), re.I) and e.get("element_token"):
                        await self.d.call("click", element_token=e["element_token"])
                        self.trial.log.write("session_closed")
                        return
        except Exception as e:  # never fail a trial over this
            self.trial.log.write("session_close_failed", error=repr(e))

    async def desktop(self, label: str) -> None:
        shot = await self.d.call("get_desktop_state", max_image_dimension=1280)
        for mime, data in shot["images"]:
            self.trial.log.image(label, mime, data)

    async def open(self) -> tuple[int, int, list[dict]]:
        """The bar, shown: ChatGPT prepared (``prepare``), its Open Skydive button pressed, at most every
        ``PRESS_EVERY_S`` (a press while Skydive starts cancels that start), and Skydive, once it runs, reopened as a
        click on its Dock icon does, which shows its bar."""
        await self.prepare()
        deadline = time.time() + BAR_WAIT_S
        attempt, last_press, last_reopen = 0, 0.0, 0.0
        while time.time() < deadline:
            found = await self.bar()
            if found:
                self.trial.log.write("bar", attempt=attempt, pid=found[0], window_id=found[1])
                await self.desktop("bar-up")
                return found
            now = time.time()
            if self.pid is not None and now - last_press > 20 and now - last_reopen > 20:
                last_reopen = now
                await self.d.call("launch_app", bundle_id=SKYDIVE)
                self.trial.log.write("reopen_skydive", pid=self.pid)
            elif now - last_press > PRESS_EVERY_S:
                attempt += 1
                last_press = now
                chat = await self.pid_of(CHATGPT_APP)
                if chat is None:
                    await self.d.call("launch_app", bundle_id=CHATGPT_APP)
                    await asyncio.sleep(8)
                    chat = await self.pid_of(CHATGPT_APP)
                pressed = False
                for w in await self.windows(chat) if chat else []:
                    elements, _ = await self.state(chat, int(w["window_id"]))
                    button = next((e for e in elements if OPEN_SKYDIVE.search(_label(e)) and e.get("element_token")), None)
                    if button:
                        await self.d.call("click", element_token=button["element_token"])
                        pressed = True
                        break
                self.trial.log.write("open_skydive", attempt=attempt, pressed=pressed)
            await asyncio.sleep(POLL_S)
        raise TimeoutError(f"Skydive's bar didn't come up within {BAR_WAIT_S:.0f}s")


#: A task's prompt ends with this when the bridge should only hand Skydive the task and answer at once, so the task
#: is typed before the sentinel is armed (the background condition); a later WAIT prompt then watches it finish.
SUBMIT_ONLY = "[[skydive:submit-only]]"
WAIT = "__skydive_wait__"
#: The task each computer's Skydive was handed in submit-only mode: its pid, bar window and when it was submitted.
ACTIVE: dict[str, dict] = {}


async def run_skydive(trial: Trial) -> str:
    name, url = deploy_driver_url(os.environ.get("SKYDIVE_VM") or None)
    trial.log.write("deploy", vm=name, url=url)
    async with streamablehttp_client(url, timeout=60, sse_read_timeout=600) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            d = Driver(session, trial.log)
            sky = Skydive(d, trial, name)
            if trial.prompt.strip() == WAIT:
                active = ACTIVE.pop(name, None)
                if not active:
                    raise RuntimeError(f"no submitted Skydive task to wait for on {name}")
                return await watch(sky, d, trial, active["pid"], active["window_id"], active["submitted"],
                                   active.get("text", ""))
            started = time.time()
            pid, window_id, elements = await sky.open()
            trial.log.write("ready", seconds=round(time.time() - started, 1))
            if trial.prompt.strip() == WARMUP:
                await sky.state(pid, window_id, shot="warm-bar")
                return f"READY Skydive's bar is up after {time.time() - started:.0f}s"
            submit_only = SUBMIT_ONLY in trial.prompt
            prompt = trial.prompt.replace(SUBMIT_ONLY, "").rstrip() + "\n"
            if V3:
                await sky.hide_chatgpt()
                await sky.clear_banners()
                await sky.cards(pid)
                again = await sky.bar()
                if again:
                    pid, window_id, elements = again
            field = next((e for e in elements if FIELD_LABEL.search(_label(e)) or FIELD_LABEL.search(str(e.get("value") or ""))),
                         None) or next(e for e in elements if re.search(r"text(field|area)", str(e.get("role", "")), re.I))
            text = typed_prompt(prompt)
            frame = field.get("frame") or {}
            point = (frame.get("x", 0) + frame.get("w", 0) / 2, frame.get("y", 0) + frame.get("h", 0) / 2)
            size = await d.call("get_screen_size")
            screen_w = float((size.get("structured") or {}).get("width") or 1920)
            sky.field_point, sky.screen_w = point, screen_w
            typing = time.time()
            how = await asyncio.to_thread(vnc_submit, name, point, screen_w, text)
            submitted = time.time()
            trial.log.write("vnc_submit", typing_seconds=round(submitted - typing, 1), **how)
            # Return doesn't always take (3 of ~50 overnight left the whole task in the composer): press it again, and
            # if Skydive still holds the task unsent, the trial is the harness's failure, not Skydive's
            for again in range(1, SUBMIT_RETRIES + 2):
                await asyncio.sleep(2.5)
                if not await sky.holds(pid, text):
                    break
                if again > SUBMIT_RETRIES:
                    trial.log.write("unsent", retries=SUBMIT_RETRIES)
                    raise RuntimeError("Skydive didn't take the task: it stayed in the composer after Return")
                trial.log.write("resubmit", attempt=again)
                await asyncio.to_thread(vnc_return, name)
                submitted = time.time()
            trial.log.write("submitted", chars=len(text), text=text, submit_only=submit_only)
            if submit_only:
                ACTIVE[name] = {"pid": pid, "window_id": window_id, "submitted": submitted, "text": text}
                return "SUBMITTED"
            return await watch(sky, d, trial, pid, window_id, submitted, text)


async def watch(sky: "Skydive", d: Driver, trial: Trial, pid: int, window_id: int, submitted: float,
                text: str = "") -> str:
    """Skydive watched until its own task store says the task has ended (the task's state leaves "active"), or until
    TIME_LIMIT_S after the task was submitted, when it's stopped. Its windows' states are logged as they change, but
    no longer decide anything: Skydive can work a minute and more without changing them."""
    baseline = await sky.signature(pid)
    trial.log.write("baseline", signature=baseline, since_submit=round(time.time() - submitted, 1))
    changed, last_sig, still_since, shots = False, baseline, time.time(), 0
    last_texts: list[str] = []
    head = " ".join(text.split())[:40]
    seen_task, misses, nudges = None, 0, 0
    while True:
        await asyncio.sleep(POLL_S)
        elapsed = time.time() - submitted
        if elapsed // 30 >= shots:
            shots += 1
            await sky.desktop(f"desk-{int(elapsed):03d}s")
        sig = await sky.signature(pid)
        texts = [v for (_w, role, label, v) in sig if v and "text" in role.lower() and not FIELD_LABEL.search(v)]
        texts += [label for (_w, role, label, v) in sig if label and "statictext" in role.lower()]
        if texts:
            last_texts = texts
        if sig != last_sig:
            trial.log.write("state", seconds=round(elapsed, 1), signature=sig)
            last_sig, still_since = sig, time.time()
            changed = changed or sig != baseline
        if V3:
            await sky.cards(pid)
            if (sky.last_card_t and nudges < NUDGE_MAX and sky.field_point and sky.vm
                    and time.time() - max(sky.last_card_t, still_since) >= NUDGE_IDLE_S):
                nudges += 1
                trial.log.write("nudge", n=nudges, seconds=round(elapsed, 1),
                                idle_s=round(time.time() - max(sky.last_card_t, still_since), 1))
                await asyncio.to_thread(vnc_submit, sky.vm, sky.field_point, sky.screen_w, "Continue.")
                still_since = time.time()
        records = await sky.task_record()
        if records is None:
            misses += 1
        else:
            if seen_task is None:
                seen_task = next((r for r in records if " ".join(str(r.get("request", "")).split())[:40] == head), None)
                if seen_task is not None:
                    trial.log.write("task", seconds=round(elapsed, 1), record=seen_task)
            if seen_task is not None:
                # the trial's task and any Skydive opened after it (a nudge may open one): done when none is active
                ours = [r for r in records if (r.get("created") or 0) >= (seen_task.get("created") or 0)]
                record = next((r for r in ours if r.get("id") == seen_task.get("id")), seen_task)
                if ours and all(r.get("state") != "active" for r in ours):
                    trial.log.write("task_ended", seconds=round(elapsed, 1), record=record, others=len(ours) - 1,
                                    store_misses=misses)
                    await sky.desktop("final")
                    await sky.close_session(pid)
                    took = max((r.get("deactivated") or 0) for r in ours) - (record.get("activated") or 0)
                    trial.log.write("finished", seconds=round(elapsed, 1), skydive_s=round(took, 1),
                                    last_change_s=round(still_since - submitted, 1), texts=last_texts, changed=changed,
                                    nudges=nudges)
                    return (f"DONE (Skydive's task {record.get('state')}, reason {record.get('reason')}, "
                            f"{took:.1f}s active)").strip()
        if trial.cancel.is_set() or elapsed > TIME_LIMIT_S:
            trial.log.write("stopping", reason="cancel" if trial.cancel.is_set() else "time limit")
            stop = await sky.stop_button(pid)
            if stop:
                await d.call("click", element_token=stop)
            await asyncio.sleep(2)
            await sky.desktop("stopped")
            await sky.close_session(pid)
            trial.log.write("finished", seconds=round(elapsed, 1), skydive_s=None, timed_out=True,
                            last_change_s=round(still_since - submitted, 1), store_misses=misses)
            return "BLOCKED Skydive was stopped at the time limit. " + " | ".join(last_texts[:6])


TRIALS: dict[str, Trial] = {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path.rstrip("/") in ("/.well-known/agent.json", "/.well-known/agent-card.json"):
            return self._send(200, {"name": "skydive", "description": "OpenAI Skydive in the ChatGPT app, driven by "
                                    "the Skydive bridge", "version": "0.1", "capabilities": {},
                                    "defaultInputModes": ["text"], "defaultOutputModes": ["text"], "skills": []})
        self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path.rstrip("/") != "/a2a":
            return self._send(404, {"error": "not found"})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except ValueError:
            return self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
        rid, method, params = req.get("id"), req.get("method"), req.get("params") or {}
        if method == "message/send":
            message = params.get("message") or {}
            prompt = "\n".join(p.get("text", "") for p in message.get("parts", []) if p.get("kind", "text") == "text")
            if any(t.state == "working" for t in TRIALS.values()):
                return self._send(200, {"jsonrpc": "2.0", "id": rid,
                                        "error": {"code": -32000, "message": "a Skydive trial is already running"}})
            trial = Trial(str(uuid.uuid4()), message.get("contextId") or str(uuid.uuid4()), prompt)
            TRIALS[trial.id] = trial
            threading.Thread(target=trial.run, daemon=True).start()
            return self._send(200, {"jsonrpc": "2.0", "id": rid, "result": trial.a2a()})
        trial = TRIALS.get(params.get("id", ""))
        if method in ("tasks/get", "tasks/cancel") and trial is None:
            return self._send(200, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32001, "message": "task not found"}})
        if method == "tasks/get":
            return self._send(200, {"jsonrpc": "2.0", "id": rid, "result": trial.a2a()})
        if method == "tasks/cancel":
            trial.cancel.set()
            trial.log.write("cancel")
            return self._send(200, {"jsonrpc": "2.0", "id": rid, "result": trial.a2a()})
        self._send(200, {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"no method {method}"}})


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8799)
    ins = sub.add_parser("inspect")
    ins.add_argument("--vm")
    ins.add_argument("--label", default="chatgpt")
    warm = sub.add_parser("warm")
    warm.add_argument("--vm")
    args = parser.parse_args()
    LOGS.mkdir(parents=True, exist_ok=True)
    if args.cmd == "inspect":
        asyncio.run(inspect(args.vm, args.label))
        return
    if args.cmd == "warm":
        trial = Trial(f"warm-{uuid.uuid4().hex[:8]}", "manual", WARMUP)
        os.environ["SKYDIVE_VM"] = args.vm or ""
        trial.run()
        print(trial.state, trial.answer, trial.log.dir)
        return
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    sys.stderr.write(f"skydive bridge on http://127.0.0.1:{args.port}\n")
    server.serve_forever()


if __name__ == "__main__":
    main()
