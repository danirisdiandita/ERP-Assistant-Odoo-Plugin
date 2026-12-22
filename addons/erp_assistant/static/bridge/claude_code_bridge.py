#!/usr/bin/env python3
"""Lets ERP Assistant answer with the Claude Code installed on this computer.

ERP Assistant > Settings > AI provider > Claude Code shows the command that installs it:

    python3 claude_code_bridge.py install      start it now and whenever you log in
    python3 claude_code_bridge.py uninstall    stop it and delete what install added
    python3 claude_code_bridge.py              run it in this terminal instead

It needs Linux, Python 3.9 and Claude Code, nothing else.

For each step of a reply, Odoo posts the system prompt, the chat and its tool definitions,
and this runs one `claude -p` turn. Claude Code gets no built-in tools, settings, plugins or
other MCP servers: it can only name an Odoo tool to call. Odoo runs the tool, under its own
rules and approvals. Your sign-in stays in Claude Code; this never reads or sends it.

Odoo needs a token for that. It gets one like an app that signs in with a web service: Odoo sends
your browser to a page here, you click Allow, and the browser takes a one-time code back, which
Odoo trades for the token. The page has a port of its own, for this computer's user only, so that
other computers, containers and users can't click Allow themselves.
"""
import argparse
import errno
import hashlib
import hmac
import html
import ipaddress
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

CONFIG_HOME = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
DATA_HOME = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
TOKEN_FILE = CONFIG_HOME / "erp-assistant" / "bridge-token"
INSTALLED_FILE = DATA_HOME / "erp-assistant" / "claude_code_bridge.py"
UNIT_FILE = CONFIG_HOME / "systemd/user/erp-assistant-bridge.service"
PORT = 8787
PAGE_PORT = 8788
# Tells Odoo whether this is the bridge it offers.
DIGEST = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
RETURN_URL = re.compile(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?/erp_assistant/claude_code/callback")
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


class OneTime:
    """Values handed out under a random key that works once, for a limited time."""

    def __init__(self, seconds):
        self.seconds, self.values, self.lock = seconds, {}, threading.Lock()

    def add(self, value):
        key, now = secrets.token_urlsafe(32), time.monotonic()
        with self.lock:
            self.values = {k: v for k, v in self.values.items() if v[0] > now}
            self.values[key] = (now + self.seconds, value)
        return key

    def take(self, key):
        with self.lock:
            expires, value = self.values.pop(key, (0, None))
        return value if expires > time.monotonic() else None


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Connect ERP Assistant</title><style>
:root {{ color-scheme: light dark; }}
body {{ font: 16px/1.5 system-ui, sans-serif; margin: 0; min-height: 100vh; display: grid; place-items: center;
  background: light-dark(#f3f4f6, #16181d); color: light-dark(#1f2937, #e5e7eb); }}
main {{ max-width: 26rem; margin: 1rem; padding: 2rem; border-radius: 1rem;
  background: light-dark(#fff, #22252c); box-shadow: 0 1px 3px #0003, 0 8px 24px #0001; }}
h1 {{ font-size: 1.3rem; line-height: 1.3; margin: 0 0 1rem; }}
ul {{ padding-left: 1.2rem; }} li {{ margin: .4rem 0; }}
form {{ display: flex; gap: .75rem; margin-top: 1.5rem; }}
button {{ font: inherit; font-weight: 600; flex: 1; padding: .6rem 1rem; border-radius: .5rem; cursor: pointer;
  border: 1px solid #8886; background: transparent; color: inherit; }}
button.allow {{ background: #714b67; border-color: #714b67; color: #fff; }}
</style></head><body><main>{body}</main></body></html>"""


class PageHandler(BaseHTTPRequestHandler):
    """The page where this computer's user allows an Odoo to use the bridge."""

    server_version = "ErpAssistantBridge"
    sys_version = ""
    timeout = 60

    def log_message(self, *args):
        pass

    def is_user(self):
        """Whether the user who runs this opened the connection, on this computer, and meant this
        address: a website can point its own name here to read and submit the page."""
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            return False
        # Someone else could use the browser's port at another loopback address.
        if self.client_address[0] != "127.0.0.1":
            return False
        return peer_uid(self.client_address[1], self.server.server_port) == os.getuid()

    def answer(self, status, body, origin=""):
        page = PAGE.format(body=body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        # Browsers hold the redirect after the form to form-action too.
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
                         f"frame-ancestors 'none'; form-action 'self' {origin}")
        self.end_headers()
        self.wfile.write(page)

    def refuse(self):
        self.answer(400, "<h1>This request can't be used</h1><p>Go back to ERP Assistant and click Connect again.</p>")

    def do_GET(self):
        url = urlsplit(self.path)
        given = {name: values[0] for name, values in parse_qs(url.query).items()}
        back, challenge, state = (given.get(name, "") for name in ("return", "challenge", "state"))
        if not (self.is_user() and url.path == "/connect" and RETURN_URL.fullmatch(back)
                and re.fullmatch(r"[0-9a-f]{64}", challenge) and re.fullmatch(r"[\w-]{16,128}", state, re.ASCII)):
            self.refuse()
            return
        if not sign_in_status(self.server.api.claude)["signed_in"]:
            self.answer(200, "<h1>Sign in to Claude Code first</h1><p>Open a terminal, run <code>claude</code> and "
                             "sign in. Then reload this page.</p>")
            return
        origin = "{0.scheme}://{0.netloc}".format(urlsplit(back))
        form = self.server.forms.add((back, challenge, state))
        self.answer(200, f"""<h1>Allow ERP Assistant to use your Claude Code?</h1>
<p>Asked by <strong>{html.escape(origin)}</strong>. Only allow it if you just clicked Connect there.</p>
<ul><li>Your chats there are answered on your Claude plan and count toward its limits.</li>
<li>It can't read your files, run commands or see your sign-in.</li></ul>
<form method="post" action="/connect"><input type="hidden" name="form" value="{form}">
<button name="do" value="cancel">Cancel</button>
<button name="do" value="allow" class="allow">Allow</button></form>""", origin)

    def do_POST(self):
        length = self.headers.get("Content-Length") or ""
        if not self.is_user() or self.path != "/connect" or not length.isdigit() or int(length) > 1000:
            self.refuse()
            return
        given = parse_qs(self.rfile.read(int(length)).decode("ascii", "replace"))
        # Only the page above holds the key, so a website can't submit the form for the user.
        asked = self.server.forms.take(given.get("form", [""])[0])
        if not asked:
            self.refuse()
            return
        back, challenge, state = asked
        if given.get("do") == ["allow"]:
            result = {"code": self.server.api.codes.add(challenge)}
        else:
            result = {"cancelled": "1"}
        self.send_response(303)
        self.send_header("Location", f"{back}?{urlencode({**result, 'state': state})}")
        self.send_header("Content-Length", "0")
        self.end_headers()


def peer_uid(client_port, server_port):
    """The user at the other end of a connection over 127.0.0.1, or None."""
    ends = [f"0100007F:{port:04X}" for port in (client_port, server_port)]
    with open("/proc/net/tcp") as connections:
        for fields in map(str.split, connections):
            if fields[1:3] == ends:
                return int(fields[7])
    return None


class Handler(BaseHTTPRequestHandler):
    """What Odoo calls. /turn and /status need the token."""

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

    def is_odoo(self):
        """Browsers have no business here: a website can point its own name at this address."""
        host, port = self.server.server_address
        if self.headers.get("Host") == f"{host}:{port}" and self.headers.get("Origin") is None:
            return True
        self.send_error(404)
        return False

    def do_GET(self):
        if not self.is_odoo():
            return
        proof = re.fullmatch(r"/proof/([\w-]{32,64})", self.path, re.ASCII)
        if self.path == "/hello":
            self.answer({"digest": DIGEST})
        elif proof:
            # Odoo checks this before it sends the token or a chat to whatever listens here.
            self.answer({"proof": hmac.new(self.server.token.encode(), proof[1].encode(), "sha256").hexdigest()})
        elif self.allowed("/status"):
            self.answer(sign_in_status(self.server.claude))

    def answer(self, values):
        body = json.dumps(values).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def connect(self, request):
        """Trade a one-time code for the token. The verifier shows that this is the Odoo that
        asked, not something that saw the code pass by."""
        code, verifier = (str(request.get(name)) if isinstance(request, dict) else "" for name in ("code", "verifier"))
        challenge = self.server.codes.take(code) or ""
        if hmac.compare_digest(hashlib.sha256(verifier.encode()).hexdigest(), challenge):
            self.answer({"token": self.server.token})
        else:
            self.send_error(403)

    def do_POST(self):
        if not self.is_odoo():
            return
        connecting = self.path == "/connect"
        if not connecting and not self.allowed("/turn"):
            return
        length = self.headers.get("Content-Length") or ""
        if not length.isdigit() or int(length) > (1000 if connecting else MAX_BODY_BYTES):
            self.send_error(413)
            return
        try:
            request = json.loads(self.rfile.read(int(length)))
        except ValueError:
            self.send_error(400)
            return
        if connecting:
            self.connect(request)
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


def sign_in_status(claude, env=None):
    try:
        done = subprocess.run([claude, "auth", "status"], env=env, capture_output=True, encoding="utf-8", timeout=15)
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
    server.codes = OneTime(60)  # The challenge that the trade for the token must answer.
    return server


def new_page_server(address, api):
    server = ThreadingHTTPServer(address, PageHandler)
    server.daemon_threads = True
    server.api, server.forms = api, OneTime(600)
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


def service_environment():
    """What the service needs from the terminal's environment, which it doesn't get: where Claude
    Code and its settings are, and the way to the internet."""
    names = ["PATH", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE"]
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY"):
        names += [name, name.lower()]
    return {name: os.environ[name] for name in names if os.environ.get(name)}


def unit_text(host):
    def quote(value):
        return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'

    command = " ".join(quote(part).replace("$", "$$") for part in (sys.executable, INSTALLED_FILE, "--host", host))
    environment = "\n".join(f"Environment={quote(f'{name}={value}')}" for name, value in service_environment().items())
    # Docker may create the address to listen on only after login, so it keeps trying.
    return f"""[Unit]
Description=ERP Assistant bridge to Claude Code
StartLimitIntervalSec=0

[Service]
ExecStart={command}
{environment}
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


def systemctl(*args):
    try:
        done = subprocess.run(["systemctl", "--user", *args], capture_output=True, encoding="utf-8")
    except OSError:
        return False
    return done.returncode == 0


def is_running(host):
    """Whether this very file answers at ``host``."""
    connection = HTTPConnection(host, PORT, timeout=2)
    try:
        connection.request("GET", "/hello")
        return json.loads(connection.getresponse().read()).get("digest") == DIGEST
    except (OSError, ValueError, AttributeError):
        return False
    finally:
        connection.close()


def install(host, claude):
    environment = {**service_environment(), "HOME": str(Path.home())}
    if not sign_in_status(claude, environment)["signed_in"]:
        sys.exit("Claude Code isn't signed in. Run `claude`, sign in, then run this again.")
    if not systemctl("show-environment"):
        sys.exit(f"This computer has no systemd to start the bridge. Run it in a terminal instead:\n\n"
                 f"    python3 {shlex.quote(os.path.abspath(__file__))} --host {host}\n")
    systemctl("stop", UNIT_FILE.name)
    if is_running(host):
        sys.exit("The bridge already runs in a terminal. Stop it there with Ctrl+C, then run this again.")
    INSTALLED_FILE.parent.mkdir(parents=True, exist_ok=True)
    if Path(__file__).resolve() != INSTALLED_FILE.resolve():
        shutil.copyfile(__file__, INSTALLED_FILE)
    UNIT_FILE.parent.mkdir(parents=True, exist_ok=True)
    UNIT_FILE.touch(mode=0o600)  # A proxy address can hold a password.
    UNIT_FILE.chmod(0o600)
    UNIT_FILE.write_text(unit_text(host), encoding="utf-8")
    if not (systemctl("daemon-reload") and systemctl("enable", UNIT_FILE.name) and systemctl("restart", UNIT_FILE.name)):
        sys.exit(f"The bridge could not start. See: systemctl --user status {UNIT_FILE.name}")
    deadline = time.monotonic() + 15
    while not is_running(host):
        if time.monotonic() > deadline:
            sys.exit(f"The bridge doesn't answer. See why: journalctl --user -u {UNIT_FILE.name} -n 20")
        time.sleep(0.3)
    print("Done. Go back to ERP Assistant and click Connect.\n")
    print("The bridge starts by itself when you log in. To remove it:")
    print(f"    python3 {shlex.quote(str(INSTALLED_FILE))} uninstall")


def uninstall():
    systemctl("disable", "--now", UNIT_FILE.name)
    for file in (UNIT_FILE, TOKEN_FILE, INSTALLED_FILE):
        file.unlink(missing_ok=True)
    systemctl("daemon-reload")
    for folder in {TOKEN_FILE.parent, INSTALLED_FILE.parent}:
        try:
            folder.rmdir()
        except OSError:
            pass  # Already gone, or it holds something else.
    print("The bridge is stopped and removed.")


def run(host, claude):
    try:
        server = new_server((host, PORT), claude, load_token())
        page = new_page_server(("127.0.0.1", PAGE_PORT), server)
    except OSError as error:
        hint = {
            errno.EADDRINUSE: "Is the bridge already running?",
            errno.EADDRNOTAVAIL: "Run it on the computer that runs your Odoo server.",
        }.get(error.errno, "")
        sys.exit(f"Can't listen on {host}: {error.strerror}. {hint}")
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    threading.Thread(target=page.serve_forever, daemon=True).start()
    print("The bridge is running. Go back to ERP Assistant and click Connect. Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        page.server_close()
        close(server)


def main():
    parser = argparse.ArgumentParser(description="Connect ERP Assistant to the Claude Code on this computer.")
    parser.add_argument("do", nargs="?", choices=["run", "install", "uninstall"], default="run")
    parser.add_argument("--host", default="127.0.0.1", type=lambda host: str(ipaddress.IPv4Address(host)),
                        help="address Odoo reaches this computer at")
    parser.add_argument("--serve-tools", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.serve_tools:
        serve_tools(options.serve_tools)
        return
    if options.do == "uninstall":
        uninstall()
        return
    claude = shutil.which("claude")
    if not claude:
        sys.exit("Claude Code isn't installed here, or `claude` isn't on your PATH.")
    if options.do == "install":
        install(options.host, claude)
    else:
        run(options.host, claude)


if __name__ == "__main__":
    main()
