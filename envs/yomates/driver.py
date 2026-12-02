"""Yomates' desktop tool as a computer driver on macOS and on Windows. Yomates is a desktop app whose agents work the
user's other apps through one tool, ``desktop``, in the background, while the user keeps working in front: it reads
an app as numbered rows from its accessibility tree and acts on a row, with no pointer move and no focus change but
for ``hover``, which a person's pointer has to do. The tool is the app's own code (``desktop.ts``), bundled into one
file, ``desktop-mcp.mjs``, which serves it as an MCP server over stdio on Node; it acts through Yomates' own driver,
``yomates-hands`` on macOS (accessibility and Quartz events posted to the app) and ``yomates-hands-win`` on Windows,
which takes over what the bench's apps need in the background and relays the rest to trycua's cua-driver 0.34.0,
found beside it in ``cua/``. Agents get what that server says at connect and lists, as pinned (``mcp-macos.json``,
``mcp-windows.json``): its instructions and its one tool. One server runs for the computer's life, started by the
first ready check, since the tool numbers rows from its last read and its driver keeps the apps it has opened; one
that stops is started afresh on the next call. It behaves the same whatever the trial's condition and takes no
settings. The computer/v1 operations are MacOSDriver's on macOS and WindowsDriver's on Windows. On macOS this
process's Python is granted Accessibility, Post Event and Screen Recording, and Node and yomates-hands, which it
starts, have them as its own. It needs ``agentenv-framework-protocol[computer,macos]`` or ``[computer,windows]`` and
the pinned downloads."""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, NamedTuple

from agentenv_protocol import ForwardedTool, computer, server_instructions
from agentenv_protocol.computer import ReadyCheck, computer_driver
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, TextContent


class _OS(NamedTuple):
    """What differs by OS: the protocol driver the computer/v1 operations run on; Node, the tool's ``--driver`` and its
    driver's executable, by their paths beside this file; the pinned manifest; each pinned file's sha256 by its path;
    what of this process's environment the server gets beside the session user's own; and the PATH it runs with,
    ``{SystemRoot}`` filled in from the environment."""

    driver: str
    node: str
    kind: str
    hands: str
    manifest: str
    pinned: dict[str, str]
    kept: tuple[str, ...]
    path: str


#: The builds env.toml downloads: the tool at the commit each OS's driver was measured with, and the drivers.
VERSION = {
    "macos": "desktop@cbb03e21 + yomates-hands@7a85e36e (mac v10)",
    "windows": "desktop@53bbb7da + yomates-hands-win@53bbb7da (v12) + cua-driver 0.34.0",
}
OSES = {
    "macos": _OS(
        "MacOSDriver",
        "node/bin/node",
        "hands",
        "bin/yomates-hands",
        "mcp-macos.json",
        {
            "node/bin/node": "2cc28a1880d0774616959f2210ee739bffa6ac695c887e8988a496a21271f6c0",
            "bin/yomates-hands": "b26501de2353a3e19dd88276b1f90202d947fbd708fc1603ed648b1fc50fd0fa",
            "desktop-mcp.mjs": "0770adb7d8fede9e9fe555b3a4f2ce28a676e885547d7038aff9ad4335e2447b",
        },
        (),
        "/usr/bin:/bin:/usr/sbin:/sbin",
    ),
    "windows": _OS(
        "WindowsDriver",
        "node/node.exe",
        "hands-win",
        "hands-win/yomates-hands-win.exe",
        "mcp-windows.json",
        {
            "node/node.exe": "dccc52de28d8df2ee22d2062424f8c563070d95d8ad70c54c4bf01d590dec14f",
            "hands-win/yomates-hands-win.exe": "9cc06714af5c2d902b0637d78b0f9240f86a0f2ea1f99a337cf2de53f54a34e4",
            "cua/cua-driver.exe": "77f5cac754b42b6a8bae126414fc8f7487432ace93466967965188e24e9e53fb",
            "desktop-mcp.mjs": "fec10506866cfb674664e5c0135440bd72ae5ca3fb04e267c53e9ee84ef0ac76",
        },
        (
            "USERNAME",
            "USERDOMAIN",
            "USERPROFILE",
            "HOMEDRIVE",
            "HOMEPATH",
            "APPDATA",
            "LOCALAPPDATA",
            "TEMP",
            "TMP",
            "SystemRoot",
            "SystemDrive",
            "windir",
            "ComSpec",
            "PATHEXT",
            "ProgramData",
            "ProgramFiles",
            "ProgramFiles(x86)",
            "ProgramW6432",
            "CommonProgramFiles",
            "PUBLIC",
            "ALLUSERSPROFILE",
            "COMPUTERNAME",
        ),
        r"{SystemRoot}\System32;{SystemRoot};{SystemRoot}\System32\Wbem;{SystemRoot}\System32\WindowsPowerShell\v1.0",
    ),
}
OS_NAME = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "macos")
OS = OSES[OS_NAME]
OSDriver = getattr(computer, OS.driver)

HERE = Path(__file__).resolve().parent
BUNDLE = HERE / "desktop-mcp.mjs"
MANIFEST = HERE / OS.manifest
#: What of this process's environment the server gets on every OS: the session user's own; none of a deploy's values.
KEPT = ("HOME", "USER", "LOGNAME", "TMPDIR", "LANG")
#: What the server's environment adds: cua-driver, which yomates-hands-win starts, sends no telemetry and stays at its
#: pinned version.
QUIET = {
    "DO_NOT_TRACK": "1",
    "CUA_DRIVER_RS_TELEMETRY_ENABLED": "false",
    "CUA_DRIVER_RS_UPDATE_CHECK": "false",
}
#: How long the server has to connect and list its tools, and how long a stopped one has to end.
START_TIMEOUT_S, CLOSE_TIMEOUT_S = 60, 10
#: The call the readiness check makes: the tool's inventory of running apps, which acts on none.
PROBE = {"action": "apps"}


@computer_driver(
    name="yomates",
    supports=[
        {"os": {"type": "macos", "display": ["aqua"]}, "arch": ["arm64"]},
        {"os": {"type": "windows", "display": ["dwm"]}, "arch": ["amd64"]},
    ],
)
class Yomates(OSDriver):
    def __init__(self) -> None:
        super().__init__()
        self._pinned: list[ReadyCheck] | None = None
        self._server = _Server()

    def forwarded_tools(self) -> list[ForwardedTool]:
        return [
            ForwardedTool.listed(t, functools.partial(self._forward, t["name"]))
            for t in _manifest()["tools"]
        ]

    @server_instructions
    def yomates_instructions(self) -> str:
        return _manifest()["instructions"]

    async def ready_checks(self) -> list[ReadyCheck]:
        """The pinned files, what the server says and lists and that its driver answers, checked until they pass
        once, and the OS's own checks, the TCC permissions on macOS and the input desktop on Windows, every time."""
        if self._pinned is None or not all(check.ok for check in self._pinned):
            self._pinned = await self._pinned_checks()
        return [*self._pinned, *await super().ready_checks()]

    async def _forward(self, tool: str, /, **arguments: Any) -> CallToolResult:
        """A call to the tool on the computer's one server, answered as the server answers it. A server that fails
        before answering may have run the action."""
        try:
            return await self._server.call(tool, arguments)
        except Exception as e:
            return CallToolResult(
                isError=True,
                content=[
                    TextContent(
                        type="text",
                        text=(
                            f"Yomates' server failed before it answered, so {tool} may have run: {_reason(e)}"
                        ),
                    )
                ],
            )

    async def _pinned_checks(self) -> list[ReadyCheck]:
        digests = await asyncio.to_thread(_digests)
        differ = sorted(
            path for path, digest in digests.items() if digest != OS.pinned[path]
        )
        checks = [
            ReadyCheck(
                "Yomates files",
                not differ,
                f"{VERSION[OS_NAME]}, as pinned"
                if not differ
                else f"these differ from the pinned {VERSION[OS_NAME]}: {', '.join(differ)}",
            )
        ]
        if differ:
            return checks
        try:
            said = await self._server.said()
            probed = await self._server.call("desktop", PROBE)
        except Exception as e:
            return [
                *checks,
                ReadyCheck(
                    "Yomates tools", False, f"its server didn't answer: {_reason(e)}"
                ),
            ]
        pinned = {t["name"]: t for t in _manifest()["tools"]}
        changed = (
            ["instructions"]
            if said["instructions"] != _manifest()["instructions"]
            else []
        )
        changed += sorted(
            name
            for name in said["tools"].keys() | pinned.keys()
            if said["tools"].get(name) != pinned.get(name)
        )
        answer = " ".join(
            c.text for c in probed.content if isinstance(c, TextContent)
        ).strip()
        return [
            *checks,
            ReadyCheck(
                "Yomates tools",
                not changed,
                f"its instructions and {len(pinned)} tool, as pinned"
                if not changed
                else f"these differ from {MANIFEST.name}: {', '.join(changed)}",
            ),
            ReadyCheck(
                "Yomates answers",
                not probed.isError and bool(answer),
                "its driver listed the computer's apps"
                if not probed.isError and answer
                else f"desktop(apps) failed: {answer[:300]}",
            ),
        ]


class _Server:
    """The tool's MCP server, one process at a time, held open by a task of its own, since a stdio client is entered
    and left in one task, and reached from any through its queue, one call at a time. One that stops is let go, and
    the next call starts another, whose driver starts afresh."""

    def __init__(self) -> None:
        self._calls: asyncio.Queue | None = None
        self._said: asyncio.Future | None = None
        self._serving: set[asyncio.Task] = set()

    async def said(self) -> dict:
        """What the running server said at connect and lists: its instructions and its tools by name."""
        self._start()
        return await asyncio.wait_for(asyncio.shield(self._said), START_TIMEOUT_S)

    async def call(self, tool: str, arguments: dict) -> CallToolResult:
        self._start()
        answer = asyncio.get_running_loop().create_future()
        self._calls.put_nowait((tool, arguments, answer))
        return await answer

    def _start(self) -> None:
        if self._calls is None:
            self._calls, self._said = (
                asyncio.Queue(),
                asyncio.get_running_loop().create_future(),
            )
            serving = asyncio.create_task(self._serve(self._calls, self._said))
            self._serving.add(serving)
            serving.add_done_callback(self._serving.discard)

    async def _serve(self, calls: asyncio.Queue, said: asyncio.Future) -> None:
        stopped: BaseException = ConnectionError("Yomates' server stopped")
        try:
            server = StdioServerParameters(
                command=str(HERE / OS.node),
                args=[str(BUNDLE), "--driver", OS.kind, "--bin", str(HERE / OS.hands)],
                env=_environment(),
                cwd=str(HERE),
            )
            async with (
                stdio_client(server) as (read, write),
                ClientSession(read, write) as session,
            ):
                initialized = await session.initialize()
                listed = (await session.list_tools()).tools
                said.set_result(
                    {
                        "instructions": initialized.instructions,
                        "tools": {
                            t.name: {
                                "name": t.name,
                                "description": t.description,
                                "inputSchema": t.inputSchema,
                            }
                            for t in listed
                        },
                    }
                )
                while True:
                    tool, arguments, answer = await calls.get()
                    if answer.done():
                        continue
                    try:
                        answer.set_result(await session.call_tool(tool, arguments))
                    except Exception as e:
                        answer.set_exception(e)
                        raise
        except Exception as e:
            stopped = e
        finally:
            if self._calls is calls:
                self._calls = None
            if not said.done():
                said.set_exception(stopped)
            said.exception()
            while not calls.empty():
                if not (answer := calls.get_nowait()[-1]).done():
                    answer.set_exception(stopped)


def _reason(e: BaseException) -> str:
    """What failed, under the task groups the MCP client wraps it in."""
    while isinstance(e, BaseExceptionGroup) and len(e.exceptions) == 1:
        e = e.exceptions[0]
    return f"{type(e).__name__}: {e}"


@functools.cache
def _manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _environment() -> dict[str, str]:
    return {
        **{name: os.environ[name] for name in (*KEPT, *OS.kept) if name in os.environ},
        "PATH": OS.path.format_map(os.environ),
        **QUIET,
    }


def _digests() -> dict[str, str | None]:
    """Each pinned file's sha256, None for one that isn't there."""
    return {
        path: hashlib.sha256((HERE / path).read_bytes()).hexdigest()
        if (HERE / path).is_file()
        else None
        for path in OS.pinned
    }
