#!/usr/bin/env python3
"""Lets ERP Assistant answer with the Claude Code installed on this computer.

Run it where you use Claude Code, then paste the connection code it prints into
ERP Assistant > Settings > AI provider > Claude Code:

    python3 claude_code_bridge.py

It needs Linux or macOS, Python 3.9 and Claude Code, nothing else. Stop it with Ctrl+C.

For each step of a reply, Odoo posts the system prompt, the chat and its tool definitions,
and this runs one `claude -p` turn. Claude Code gets no built-in tools, settings, plugins or
other MCP servers: it can only name an Odoo tool to call. Odoo runs the tool, under its own
rules and approvals. Your sign-in stays in Claude Code; this never reads or sends it.
"""
import argparse
import errno
import hmac
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOKEN_FILE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "erp-assistant" / "bridge-token"
TOOL_PREFIX = "mcp__odoo__"
MAX_BODY_BYTES = 200 * 1024 * 1024
STEP_SECONDS = 240
PING_SECONDS = 5
MAX_TURNS_AT_ONCE = 3
# Claude Code marks its cache after details that follow the chat, so the next step never matches it.
# A marker at the end of the chat does. The API refuses one that doesn't fit Claude Code's own,
# whose lifetime depends on the plan, so these are tried in turn.
CACHE_MARKERS = [{"type": "ephemeral", "ttl": "1h"}, {"type": "ephemeral"}, None]
STOPS = {"tool_use": "tool_use", "max_tokens": "max_tokens", "refusal": "refusal"}


class BridgeError(Exception):
    """Something the person chatting should read."""


# ------------------------------------------------------- the MCP server Claude Code starts


def serve_tools(path):
    """Tell Claude Code which Odoo tools exist. Calls are never answered: Odoo runs them."""
    tools = json.loads(Path(path).read_text(encoding="utf-8"))
    for line in sys.stdin:
        request = json.loads(line)
        if "id" not in request:
            continue
        reply = {"jsonrpc": "2.0", "id": request["id"]}
        if request["method"] == "initialize":
            reply["result"] = {
                "protocolVersion": request["params"]["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "odoo", "version": "1"},
            }
        elif request["method"] == "tools/list":
            reply["result"] = {"tools": tools}
        elif request["method"] == "ping":
            reply["result"] = {}
        else:
            reply["error"] = {"code": -32601, "message": "Odoo runs its tools itself."}
        print(json.dumps(reply), flush=True)


# --------------------------------------------------------------------- one Claude Code turn


class Turn:
    """Collects the reply from the Messages API events Claude Code passes on."""

    def __init__(self):
        self.model = ""
        self.stop = None  # Until the model says why it stopped, the reply is not whole.
        self.usage = {}
        self.blocks = {}

    def add(self, event):
        """Returns the text to show for ``event``, if any."""
        kind = event["type"]
        if kind == "message_start":
            self.model = event["message"].get("model") or ""
            self.usage.update(event["message"].get("usage") or {})
        elif kind == "content_block_start":
            later = any(block["type"] == "text" for block in self.blocks.values())
            self.blocks[event["index"]] = {**event["content_block"], "parts": []}
            if event["content_block"]["type"] == "text" and later:
                return "\n"
        elif kind == "content_block_delta":
            delta = event["delta"]
            piece = delta.get("text") or delta.get("partial_json")
            if piece:
                self.blocks[event["index"]]["parts"].append(piece)
            return delta.get("text")
        elif kind == "message_delta":
            self.stop = STOPS.get(event["delta"].get("stop_reason"), "end")
            self.usage.update({k: v for k, v in (event.get("usage") or {}).items() if v is not None})
        return None

    def result(self):
        texts, calls = [], []
        for _index, block in sorted(self.blocks.items()):
            content = "".join(block["parts"])
            if block["type"] == "text":
                texts.append(content)
            elif block["type"] == "tool_use":
                try:
                    arguments = json.loads(content or "{}")
                except ValueError:
                    arguments = None
                calls.append({
                    "id": block["id"], "name": block["name"].removeprefix(TOOL_PREFIX), "arguments": arguments,
                })
        return {
            "text": "\n".join(texts).strip(),
            "tool_calls": calls,
            "stop": self.stop,
            "model": self.model,
            "usage": {
                "input": self.usage.get("input_tokens") or 0,
                "output": self.usage.get("output_tokens") or 0,
                "cache_read": self.usage.get("cache_read_input_tokens") or 0,
                "cache_write": self.usage.get("cache_creation_input_tokens") or 0,
            },
        }


def command(claude, folder, model):
    args = [
        claude, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
        "--include-partial-messages", "--max-turns", "1", "--no-session-persistence",
        # Nothing of this computer: no built-in tools, no settings, only the server below.
        "--tools", "", "--disable-slash-commands", "--setting-sources", "", "--strict-mcp-config",
        "--mcp-config", str(folder / "mcp.json"), "--system-prompt-file", str(folder / "system.txt"),
        "--effort", "medium",
    ]
    return args + (["--model", model] if model else [])


def stop_process(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def forget(work):
    """Claude Code keeps the images it gets in a folder named after the one it runs in, even
    without session persistence. ``work`` is new for each turn, so that folder is only ours."""
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    shutil.rmtree(config / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(work)), ignore_errors=True)


def safe_content(content):
    """Claude Code itself reads the file that ``@path`` in a prompt names, whatever its tools are,
    and runs a prompt that starts with ``/``. Chats quote customers, so neither may get through:
    text must be the JSON Odoo sends, where an @ can be written as an escape."""
    safe = []
    for block in content:
        if block["type"] == "text":
            if not isinstance(json.loads(block["text"]), dict):
                raise ValueError("Not a line of the chat.")
            safe.append({"type": "text", "text": block["text"].strip().replace("@", "\\u0040")})
        elif block["type"] in ("image", "document") and block["source"]["type"] == "base64":
            source = {name: block["source"][name] for name in ("type", "media_type", "data")}
            safe.append({"type": block["type"], "source": source})
        else:
            raise ValueError("Unknown content.")
    return safe


def run_turn(claude, request, emit, started, marker=None):
    """Run one turn, passing text to ``emit``; returns the turn. ``started`` gets the process."""
    try:
        content = safe_content(request["content"])
    except (KeyError, TypeError, ValueError) as error:
        raise BridgeError("The bridge can't read this chat. Download the bridge again.") from error
    if marker:
        content[-1]["cache_control"] = marker
    with tempfile.TemporaryDirectory(prefix="erp-assistant-") as name:
        folder = Path(name).resolve()
        work = folder / "work"
        work.mkdir()
        (folder / "system.txt").write_text(request["system"], encoding="utf-8")
        (folder / "tools.json").write_text(json.dumps(request["tools"]), encoding="utf-8")
        server = {"command": sys.executable, "args": [os.path.abspath(__file__), "--serve-tools", str(folder / "tools.json")]}
        (folder / "mcp.json").write_text(json.dumps({"mcpServers": {"odoo": server}}), encoding="utf-8")
        message = {"type": "user", "message": {"role": "user", "content": content}}
        (folder / "input.jsonl").write_text(json.dumps(message) + "\n", encoding="utf-8")
        env = {key: value for key, value in os.environ.items() if key != "CLAUDECODE"}
        env["ENABLE_TOOL_SEARCH"] = "false"
        # The second lock on what safe_content keeps out.
        env["CLAUDE_CODE_DISABLE_ATTACHMENTS"] = "1"
        # Its answers would come without the events this reads.
        env["CLAUDE_CODE_DISABLE_NONSTREAMING_FALLBACK"] = "1"
        # Longer tool descriptions are cut, and Odoo lists its business actions in one.
        env["CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH"] = "200000"
        with open(folder / "input.jsonl", encoding="utf-8") as stdin, open(folder / "errors.txt", "wb") as stderr:
            try:
                process = subprocess.Popen(
                    command(claude, folder, request.get("model")), cwd=work, env=env, stdin=stdin,
                    stdout=subprocess.PIPE, stderr=stderr, encoding="utf-8", start_new_session=True,
                )
            except OSError as error:
                raise BridgeError("Claude Code could not start. Start the bridge again.") from error
        started(process)
        try:
            return read_turn(process.stdout, emit, folder / "errors.txt", bool(request["tools"]))
        finally:
            stop_process(process)
            process.stdout.close()
            process.wait()
            forget(work)


def run_cached_turn(server, request, emit, started):
    while True:
        marker = CACHE_MARKERS[server.marker]
        try:
            return run_turn(server.claude, request, emit, started, marker)
        except BridgeError as error:
            if not marker or "cache_control" not in str(error):
                raise
            server.marker = min(CACHE_MARKERS.index(marker) + 1, len(CACHE_MARKERS) - 1)


def read_turn(lines, emit, errors, has_tools):
    turn, checked = Turn(), False
    for line in lines:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        kind = message.get("type")
        if kind == "system" and message.get("subtype") == "init":
            tools = message.get("tools") or []
            if any(not tool.startswith(TOOL_PREFIX) for tool in tools):
                raise BridgeError("Claude Code started with tools of its own, so it was stopped. Update the bridge.")
            if has_tools and not tools:
                raise BridgeError("Claude Code could not load the Odoo tools. Try again.")
            checked = True
        elif kind == "stream_event" and checked:
            if message["event"]["type"] == "message_start":
                turn = Turn()  # Claude Code tried again, so what came before doesn't count.
            text = turn.add(message["event"])
            if text:
                emit(text)
            # Claude Code also ends a message whose connection broke, then tries again.
            if message["event"]["type"] == "message_stop" and turn.stop:
                return turn.result()
        elif kind == "result":
            detail = message.get("result") or " ".join(map(str, message.get("errors") or []))
            raise BridgeError(f"Claude Code: {(detail or 'it stopped without an answer.')[:300]}")
    detail = errors.read_text(encoding="utf-8", errors="replace").strip()
    raise BridgeError(f"Claude Code stopped without an answer. {detail[:300]}".strip())


# --------------------------------------------------------------------------- the HTTP server


class Handler(BaseHTTPRequestHandler):
    server_version = "ErpAssistantBridge"
    sys_version = ""
    timeout = 60

    def log_message(self, *args):
        pass

    def allowed(self, path):
        expected = f"Bearer {self.server.token}"
        given = self.headers.get("Authorization") or ""
        if hmac.compare_digest(given.encode(), expected.encode()) and self.path == path:
            return True
        self.send_error(404)
        return False

    def do_GET(self):
        if not self.allowed("/status"):
            return
        body = json.dumps(sign_in_status(self.server.claude)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if not self.allowed("/turn"):
            return
        length = self.headers.get("Content-Length") or ""
        if not length.isdigit() or int(length) > MAX_BODY_BYTES:
            self.send_error(413)
            return
        try:
            request = json.loads(self.rfile.read(int(length)))
        except ValueError:
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        self.stream(request)

    def stream(self, request):
        if not self.server.slots.acquire(blocking=False):
            line = {"error": "Claude Code is busy with other replies. Try again in a minute."}
            self.wfile.write(json.dumps(line).encode() + b"\n")
            return
        lock, over, processes = threading.Lock(), threading.Event(), []
        self.server.turns.append(processes)
        timed_out = threading.Event()

        def send(**line):
            with lock:
                self.wfile.write(json.dumps(line).encode() + b"\n")
                self.wfile.flush()

        def watch():
            """Notices that Odoo went away, and ends a turn that takes too long."""
            waited = 0
            while not over.wait(PING_SECONDS):
                waited += PING_SECONDS
                try:
                    send(ping=True)
                except OSError:
                    break
                if waited >= STEP_SECONDS:
                    timed_out.set()
                    break
            else:
                return
            for process in processes:
                stop_process(process)

        threading.Thread(target=watch, daemon=True).start()
        try:
            turn = run_cached_turn(self.server, request, lambda text: send(text=text), processes.append)
            send(turn=turn)
        except BridgeError as error:
            message = "Claude Code took too long to answer." if timed_out.is_set() else str(error)
            try:
                send(error=message)
            except OSError:
                pass
        except OSError:
            pass  # Odoo went away; the turn was stopped.
        finally:
            over.set()
            self.server.slots.release()
            self.server.turns.remove(processes)


def sign_in_status(claude):
    try:
        done = subprocess.run([claude, "auth", "status"], capture_output=True, encoding="utf-8", timeout=15)
        return {"signed_in": bool(json.loads(done.stdout).get("loggedIn"))}
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        return {"signed_in": False}


def new_server(address, claude, token):
    server = ThreadingHTTPServer(address, Handler)
    server.daemon_threads = True
    server.claude, server.token = claude, token
    server.slots = threading.BoundedSemaphore(MAX_TURNS_AT_ONCE)
    server.marker = 0
    server.turns = []  # For each turn under way, the processes it started.
    return server


def close(server):
    """Stop the turns under way and let them delete their files, which hold the chat."""
    deadline = time.monotonic() + 5
    while server.turns and time.monotonic() < deadline:
        for processes in list(server.turns):
            for process in processes:
                stop_process(process)
        time.sleep(0.05)
    server.server_close()


def interrupt(*_args):
    raise KeyboardInterrupt


def load_token():
    try:
        token = TOKEN_FILE.read_text().strip()
        if len(token) >= 32:
            return token
    except OSError:
        pass
    token = secrets.token_urlsafe(32)
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.unlink(missing_ok=True)
    with open(os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(token)
    return token


def main():
    parser = argparse.ArgumentParser(description="Connect ERP Assistant to the Claude Code on this computer.")
    parser.add_argument("--host", default="127.0.0.1", help="address Odoo reaches this computer at")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--serve-tools", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.serve_tools:
        serve_tools(options.serve_tools)
        return
    claude = shutil.which("claude")
    if not claude:
        sys.exit("Claude Code isn't installed here, or `claude` isn't on your PATH.")
    if not sign_in_status(claude)["signed_in"]:
        sys.exit("Claude Code isn't signed in. Run `claude`, sign in, then start this again.")
    try:
        server = new_server((options.host, options.port), claude, load_token())
    except OSError as error:
        hint = {
            errno.EADDRINUSE: "Is the bridge already running?",
            errno.EADDRNOTAVAIL: "Run it on the computer that runs your Odoo server.",
        }.get(error.errno, "")
        sys.exit(f"Can't listen on {options.host}:{options.port}: {error.strerror}. {hint}")
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    print("ERP Assistant can now use Claude Code on this computer.\n")
    print("Connection code (keep it secret, it lets its holder use your Claude plan):\n")
    print(f"    http://{options.host}:{options.port}/{server.token}\n")
    print("Paste it into ERP Assistant > Settings > AI provider > Claude Code.")
    print("Leave this window open while you chat. Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        close(server)


if __name__ == "__main__":
    main()
