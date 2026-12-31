#!/usr/bin/env python3
"""Sync QwenNote minutes into the local oqs-knowledge repository.

The sync is deliberately mechanical: it copies the title, tags, keywords,
AI summary, action items and transcript from the QwenNote MCP server without
running any model over them.  Credentials live outside the repository in
``~/.config/qwennote-sync/oauth.json`` (mode 600); the generated Markdown lives
in ``/Users/myhsia/GitHub/Dou_Group/knowledge/notes``.

Commands:

    qwennote-sync.py auth             # one-time browser OAuth authorization
    qwennote-sync.py run              # launchd loop; interval from config.json
    qwennote-sync.py sync             # one incremental sync
    qwennote-sync.py sync --full      # refresh every note's details
    qwennote-sync.py sync --dry-run   # show what would change, write nothing
"""

# %%
import argparse
import base64
import datetime as dt
import fcntl
import hashlib
import html
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

MCP_URL = "https://minutes.qwennote.cn/mcp"
ISSUER = "https://minutes.qwennote.cn"
SCOPE = "qwennote:read"
DISCOVERY_URL = f"{ISSUER}/.well-known/oauth-authorization-server"

STATE_DIR = Path.home() / ".config" / "qwennote-sync"
CREDENTIALS_PATH = STATE_DIR / "oauth.json"
CONFIG_PATH = STATE_DIR / "config.json"
STATE_PATH = STATE_DIR / "state.json"
LOCK_PATH = STATE_DIR / "sync.lock"
MANUAL_LOCK_PATH = STATE_DIR / "manual.lock"
CACHE_DIR = Path.home() / ".cache" / "opencode"
STATUS_PATH = CACHE_DIR / "qwennote-sync.json"
LOGIN_TIMEOUT = 600
DEFAULT_SYNC_INTERVAL = 60

REPO = Path("/Users/myhsia/GitHub/Dou_Group/knowledge")
NOTES_DIR = REPO / "notes"
SHANGHAI = ZoneInfo("Asia/Shanghai")
COMPLETED_STATUS = 14
FORMAT_VERSION = 2
DETAIL_REFRESH_SECONDS = 6 * 3600
PENDING_SUMMARY_RETRY_SECONDS = 10 * 60
TRANSCRIPT_RETRY_SECONDS = 24 * 3600
HTTP_TIMEOUT = 45
RETRY_DELAYS = (1, 3, 8)


class SyncError(RuntimeError):
    """An error worth printing in the launchd log."""


def log(message):
    stamp = dt.datetime.now(SHANGHAI).isoformat(timespec = "seconds")
    print(f"{stamp} {message}", flush = True)


def write_json_atomic(path, value, mode = 0o600):
    path.parent.mkdir(mode = 0o700, parents = True, exist_ok = True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii = False, indent = 2) + "\n", encoding = "utf-8")
    os.chmod(tmp, mode)
    tmp.replace(path)


def read_json(path, default = None):
    try:
        return json.loads(path.read_text(encoding = "utf-8"))
    except FileNotFoundError:
        return default
    except json.JSONDecodeError as error:
        raise SyncError(f"cannot parse {path}: {error}") from error


def now_millis():
    return int(time.time() * 1000)


def read_status():
    value = read_json(STATUS_PATH, {})
    return value if isinstance(value, dict) else {}


def write_status(**updates):
    current = read_status()
    current.update(updates)
    current["updatedAt"] = now_millis()
    try:
        write_json_atomic(STATUS_PATH, current, mode = 0o644)
    except OSError:
        pass


def record_failure(error):
    write_status(
        running = False,
        ok = False,
        error = str(error),
        lastAttemptAt = now_millis(),
        intervalSeconds = load_config()["sync_interval_seconds"],
    )


def status_counts(entries):
    return {
        "notes": len(entries),
        "pendingSummaries": sum(1 for entry in entries.values() if entry.get("summary_status") == "pending"),
        "unavailableTranscripts": sum(1 for entry in entries.values() if entry.get("transcript_status") == "unavailable"),
    }


def load_config():
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding = "utf-8"))
    except (OSError, json.JSONDecodeError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    try:
        interval = int(raw.get("sync_interval_seconds", DEFAULT_SYNC_INTERVAL))
    except (TypeError, ValueError):
        interval = DEFAULT_SYNC_INTERVAL
    return {"sync_interval_seconds": max(1, interval)}


def http_request(url, payload = None, form = None, headers = None, method = None, timeout = HTTP_TIMEOUT):
    request_headers = {"Accept": "application/json", "User-Agent": "qwennote-sync/1"}
    if headers:
        request_headers.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii = False).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    elif form is not None:
        data = urllib.parse.urlencode(form).encode("utf-8")
        request_headers["Content-Type"] = "application/x-www-form-urlencoded"
    request = urllib.request.Request(url, data = data, headers = request_headers, method = method or ("POST" if data is not None else "GET"))
    with urllib.request.urlopen(request, timeout = timeout) as response:
        raw = response.read().decode("utf-8", errors = "replace")
        return json.loads(raw) if raw.strip() else {}


# %% OAuth


def discover():
    metadata = http_request(DISCOVERY_URL)
    if not metadata.get("authorization_endpoint") or not metadata.get("token_endpoint"):
        raise SyncError("OAuth discovery did not return authorization/token endpoints")
    return metadata


def pkce_pair():
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).decode().rstrip("=")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


def save_credentials(credentials):
    write_json_atomic(CREDENTIALS_PATH, credentials, mode = 0o600)


def load_credentials():
    credentials = read_json(CREDENTIALS_PATH)
    if not credentials or not credentials.get("refresh_token") or not credentials.get("client_id"):
        raise SyncError("not authorized; run: python3 ~/.config/opencode/scripts/qwennote-sync.py auth")
    return credentials


def oauth_token(token_endpoint, form):
    try:
        return http_request(token_endpoint, form = form)
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", errors = "replace")
        raise SyncError(f"token endpoint returned HTTP {error.code}: {body[:300]}") from error


def refresh_credentials(credentials):
    response = oauth_token(
        credentials["token_endpoint"],
        {
            "grant_type": "refresh_token",
            "refresh_token": credentials["refresh_token"],
            "client_id": credentials["client_id"],
        },
    )
    if not response.get("access_token"):
        raise SyncError("token refresh returned no access_token")
    credentials["access_token"] = response["access_token"]
    credentials["refresh_token"] = response.get("refresh_token") or credentials["refresh_token"]
    credentials["expires_at"] = time.time() + int(response.get("expires_in", 3600)) - 30
    credentials["scope"] = response.get("scope") or credentials.get("scope")
    save_credentials(credentials)
    return credentials


def authorize():
    metadata = discover()
    server = HTTPServer(("127.0.0.1", 0), CallbackHandler)
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}/callback"
    CallbackHandler.result = None
    registration = http_request(
        metadata["registration_endpoint"],
        payload = {
            "client_name": "oqs-knowledge-sync",
            "redirect_uris": [redirect_uri],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": SCOPE,
        },
    )
    client_id = registration.get("client_id")
    if not client_id:
        server.server_close()
        raise SyncError(f"client registration returned no client_id: {registration}")
    verifier, challenge = pkce_pair()
    state = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")
    authorize_url = metadata["authorization_endpoint"] + "?" + urllib.parse.urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "redirect_uri": redirect_uri,
            "state": state,
            "scope": SCOPE,
            "resource": MCP_URL,
        }
    )
    print("Open this URL to authorize QwenNote sync:", flush = True)
    print(authorize_url, flush = True)
    try:
        subprocess.Popen(["open", authorize_url], stdout = subprocess.DEVNULL, stderr = subprocess.DEVNULL)
    except OSError:
        pass
    server.timeout = 1
    deadline = time.time() + LOGIN_TIMEOUT
    try:
        while CallbackHandler.result is None and time.time() < deadline:
            server.handle_request()
    finally:
        server.server_close()
    result = CallbackHandler.result
    if result is None:
        raise SyncError("authorization timed out")
    if result.get("error"):
        raise SyncError(f"authorization failed: {result['error']}")
    if result.get("state") != state:
        raise SyncError("authorization state mismatch")
    code = result.get("code")
    if not code:
        raise SyncError("authorization callback returned no code")
    response = oauth_token(
        metadata["token_endpoint"],
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verifier,
            "resource": MCP_URL,
        },
    )
    if not response.get("access_token"):
        raise SyncError("token exchange returned no access_token")
    credentials = {
        "client_id": client_id,
        "token_endpoint": metadata["token_endpoint"],
        "issuer": metadata.get("issuer", ISSUER),
        "resource": MCP_URL,
        "scope": response.get("scope") or SCOPE,
        "access_token": response["access_token"],
        "refresh_token": response.get("refresh_token"),
        "expires_at": time.time() + int(response.get("expires_in", 3600)) - 30,
        "obtained_at": time.time(),
    }
    if not credentials["refresh_token"]:
        raise SyncError("token response returned no refresh_token")
    save_credentials(credentials)
    print("QwenNote sync authorized.", flush = True)


class CallbackHandler(BaseHTTPRequestHandler):
    result = None

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/callback":
            self.send_response(404)
            self.end_headers()
            return
        query = urllib.parse.parse_qs(parsed.query)
        CallbackHandler.result = {key: values[0] for key, values in query.items()}
        ok = "code" in CallbackHandler.result and "error" not in CallbackHandler.result
        body = "授权成功，可以关闭此页面。\n" if ok else "授权失败，请回到终端查看错误。\n"
        encoded = body.encode("utf-8")
        self.send_response(200 if ok else 400)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


# %% MCP client


def parse_rpc_body(raw, request_id):
    text = raw.strip()
    if not text:
        return {}
    if text.startswith("event:") or text.startswith("data:") or "\ndata:" in text:
        messages = []
        for line in text.splitlines():
            if line.startswith("data:"):
                payload = line[5:].strip()
                if not payload or payload == "[DONE]":
                    continue
                try:
                    messages.append(json.loads(payload))
                except json.JSONDecodeError:
                    continue
        for message in reversed(messages):
            if message.get("id") == request_id:
                return message
        return messages[-1] if messages else {}
    return json.loads(text)


class MCPClient:
    def __init__(self):
        self.credentials = load_credentials()
        if time.time() >= self.credentials.get("expires_at", 0):
            self.credentials = refresh_credentials(self.credentials)
        self.session_id = None
        self.next_id = 0
        self.initialize()

    def headers(self):
        headers = {
            "Authorization": f"Bearer {self.credentials['access_token']}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-03-26",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    def post(self, payload, expect_response = True):
        for attempt, delay in enumerate((None,) + RETRY_DELAYS):
            if delay is not None:
                time.sleep(delay)
            request = urllib.request.Request(
                MCP_URL,
                data = json.dumps(payload, ensure_ascii = False).encode("utf-8"),
                headers = self.headers(),
                method = "POST",
            )
            try:
                with urllib.request.urlopen(request, timeout = HTTP_TIMEOUT) as response:
                    session_id = response.headers.get("Mcp-Session-Id")
                    if session_id:
                        self.session_id = session_id
                    raw = response.read().decode("utf-8", errors = "replace")
                    if not expect_response:
                        return {}
                    return parse_rpc_body(raw, payload.get("id"))
            except urllib.error.HTTPError as error:
                if error.code == 401 and attempt == 0:
                    self.credentials = refresh_credentials(self.credentials)
                    continue
                body = error.read().decode("utf-8", errors = "replace")
                raise SyncError(f"MCP HTTP {error.code}: {body[:300]}") from error
            except (urllib.error.URLError, TimeoutError, ConnectionError, socket.timeout, json.JSONDecodeError) as error:
                if attempt == len(RETRY_DELAYS):
                    raise SyncError(f"MCP request failed: {error}") from error
        raise SyncError("MCP request failed after retries")

    def initialize(self):
        self.next_id += 1
        response = self.post(
            {
                "jsonrpc": "2.0",
                "id": self.next_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "oqs-knowledge-sync", "version": "1.0"},
                },
            }
        )
        if response.get("error"):
            raise SyncError(f"MCP initialize failed: {response['error']}")
        self.post({"jsonrpc": "2.0", "method": "notifications/initialized"}, expect_response = False)

    def call(self, name, arguments = None):
        self.next_id += 1
        response = self.post(
            {
                "jsonrpc": "2.0",
                "id": self.next_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments or {}},
            }
        )
        if response.get("error"):
            raise SyncError(f"MCP {name} failed: {response['error']}")
        result = response.get("result") or {}
        if result.get("isError"):
            texts = [item.get("text", "") for item in result.get("content") or []]
            raise SyncError(f"MCP {name} returned an error: {' '.join(texts)[:300]}")
        texts = [item.get("text", "") for item in result.get("content") or [] if item.get("type") == "text"]
        text = "\n".join(texts)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text


# %% Markdown rendering


def format_clock(milliseconds, with_hours = False):
    total = max(0, int(round((milliseconds or 0) / 1000)))
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    if with_hours or hours:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def parse_todo_content(value):
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("{"):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict) and isinstance(parsed.get("value"), str):
                    return parsed["value"]
            except json.JSONDecodeError:
                pass
        return value
    return str(value or "")


def slugify(title):
    slug = re.sub(r"[^\w\u3400-\u9fff-]+", "-", title.strip(), flags = re.UNICODE)
    slug = re.sub(r"-+", "-", slug).strip("-_")
    return slug[:80] or "untitled"


def yaml_string(value):
    return json.dumps(value, ensure_ascii = False)


def build_markdown(note, details):
    created = dt.datetime.fromtimestamp(note["gmtCreate"] / 1000, SHANGHAI)
    created_iso = created.isoformat(timespec = "seconds")
    title = details["title"] or note.get("title") or ""
    summary = (details.get("summary") or "").strip()
    summary_status = "ready" if details.get("has_summary") and summary else "pending"
    keywords = [str(item) for item in details.get("keywords") or []]
    todos = details.get("todos") or []
    paragraphs = details.get("paragraphs") or []
    transcript_error = details.get("transcript_error") or ""
    transcript_status = "unavailable" if transcript_error else "available"
    frontmatter = [
        "---",
        f"uuid: {yaml_string(note['uuid'])}",
        f"title: {yaml_string(title)}",
        f"created: {yaml_string(created_iso)}",
        f"duration_ms: {int(note.get('durationMillis') or details.get('duration_millis') or 0)}",
        f"media_type: {yaml_string(note.get('mediaType') or details.get('media_type') or '')}",
        f"collected: {'true' if note.get('collected') else 'false'}",
        f"share_url: {yaml_string(details.get('share_url') or '')}",
        f"keywords: {json.dumps(keywords, ensure_ascii = False)}",
        f"summary_status: {yaml_string(summary_status)}",
        f"transcript_status: {yaml_string(transcript_status)}",
        "---",
    ]
    body = [f"# {title}", ""]
    if keywords:
        body += [f"关键词：{', '.join(keywords)}", ""]
    body += ["## 会议总结", ""]
    if summary_status == "ready":
        body.append(summary)
    else:
        body.append("_摘要尚未生成，后续同步会自动重试。_")
    if todos:
        body += ["", "## 待办", ""]
        for todo in todos:
            content = parse_todo_content(todo.get("content")).strip()
            body.append(f"- [ ] {content}")
            assignee = todo.get("assignee")
            due_date = todo.get("dueDate")
            start_time = todo.get("startTime")
            if assignee:
                body.append(f"  - 负责人：{assignee}")
            if due_date not in (None, ""):
                body.append(f"  - 截止时间：{due_date}")
            if start_time not in (None, ""):
                body.append(f"  - 开始时间：{start_time}")
    body += ["", "---", "", "## 转写", ""]
    if paragraphs:
        with_hours = int(note.get("durationMillis") or 0) >= 3600 * 1000
        for paragraph in paragraphs:
            speaker = paragraph.get("speakerName") or "未知发言人"
            start = format_clock(paragraph.get("startTime"), with_hours)
            end = format_clock(paragraph.get("endTime"), with_hours)
            content = (paragraph.get("content") or "").strip()
            body.append(f"**[{start} - {end}] {speaker}**")
            body.append("")
            body.append(content)
            body.append("")
    elif transcript_error:
        body += [f"_转写暂不可用：{transcript_error}_", ""]
    else:
        body += ["_暂无转写内容。_", ""]
    return "\n".join(frontmatter).rstrip() + "\n\n" + "\n".join(body).rstrip() + "\n"


def tag_folder(tag):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", tag.strip())
    name = re.sub(r"-+", "-", name).strip(" .-")
    return name[:120]


def note_relative_paths(note, title, tags):
    created = dt.datetime.fromtimestamp(note["gmtCreate"] / 1000, SHANGHAI)
    short = hashlib.sha1(note["uuid"].encode("utf-8")).hexdigest()[:8]
    filename = f"{created:%Y-%m-%d}-{slugify(title)}-{short}.md"
    folders = [tag_folder(tag) for tag in tags if tag_folder(tag)]
    if not folders:
        return [Path("notes") / filename]
    return [Path("notes") / folder / filename for folder in dict.fromkeys(folders)]


# %% Sync


def list_all_notes(client):
    notes = []
    token = None
    while True:
        arguments = {"pageSize": 20}
        if token:
            arguments["nextToken"] = token
        response = client.call("list_my_minutes", arguments)
        notes.extend(response.get("items") or [])
        token = response.get("nextToken")
        if not response.get("hasMore") or not token:
            break
    return notes


def tag_map(client):
    response = client.call("list_minutes_tags", {})
    names = []
    mapping = {}
    for tag in response.get("tags") or []:
        name = tag.get("displayName")
        tag_id = tag.get("tagId")
        if not name or not tag_id:
            continue
        names.append(name)
        token = None
        while True:
            arguments = {"tagId": tag_id, "maxResults": 20}
            if token:
                arguments["nextToken"] = token
            page = client.call("list_minutes_by_tag", arguments)
            for item in page.get("items") or []:
                mapping.setdefault(item.get("uuid"), []).append(name)
            token = page.get("nextToken")
            if not page.get("hasMore") or not token:
                break
    for uuid, values in mapping.items():
        mapping[uuid] = sorted(dict.fromkeys(values), key = lambda value: names.index(value) if value in names else len(names))
    return names, mapping


def scan_notes_on_disk():
    existing = {}
    if not NOTES_DIR.exists():
        return existing
    for path in NOTES_DIR.rglob("*.md"):
        try:
            text = path.read_text(encoding = "utf-8")
        except OSError:
            continue
        match = re.search(r'^uuid:\s*"([^"]+)"', text, flags = re.MULTILINE)
        if match:
            existing.setdefault(match.group(1), []).append(str(path.relative_to(REPO)))
    return existing


def fetch_details(client, uuid):
    basic = client.call("get_minutes_basic_info", {"taskUuid": uuid})
    summary = client.call("get_minutes_ai_summary", {"taskUuid": uuid})
    keywords = client.call("get_minutes_keywords", {"taskUuid": uuid})
    todos = client.call("list_minutes_todos", {"taskUuid": uuid})
    paragraphs = []
    transcript_error = ""
    try:
        token = None
        while True:
            arguments = {"taskUuid": uuid, "maxResults": 500, "direction": 0}
            if token:
                arguments["nextToken"] = token
            page = client.call("get_minutes_transcription", arguments)
            paragraphs.extend(page.get("paragraphs") or [])
            token = page.get("nextToken")
            if not page.get("hasMore") or not token:
                break
    except SyncError as error:
        message = str(error)
        if "plan does not cover" in message:
            transcript_error = message
            paragraphs = []
        else:
            raise
    return {
        "title": basic.get("title") or "",
        "duration_millis": basic.get("durationMillis"),
        "media_type": basic.get("mediaType") or "",
        "share_url": basic.get("shareUrl") or "",
        "has_summary": bool(summary.get("hasSummary")),
        "summary": summary.get("fullSummary") or "",
        "keywords": keywords.get("keywords") or [],
        "todos": todos.get("todos") or [],
        "paragraphs": paragraphs,
        "transcript_error": transcript_error,
    }


def fingerprint_for(note, tags):
    payload = {
        "title": note.get("title"),
        "gmtCreate": note.get("gmtCreate"),
        "durationMillis": note.get("durationMillis"),
        "mediaType": note.get("mediaType"),
        "collected": note.get("collected"),
        "fullTextSummary": note.get("fullTextSummary"),
        "tags": tags,
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii = False, sort_keys = True).encode("utf-8")).hexdigest()


def git(*args, env = None):
    result = subprocess.run(["git", "-C", str(REPO), *args], capture_output = True, text = True, env = env)
    if result.returncode != 0:
        raise SyncError(f"git {' '.join(args)} failed: {(result.stderr or result.stdout).strip()[:400]}")
    return result.stdout.strip()


def push_environment():
    env = os.environ.copy()
    proxy_path = Path.home() / ".config" / "opencode" / "proxy"
    try:
        proxy = proxy_path.read_text(encoding = "utf-8").strip()
    except OSError:
        proxy = ""
    if proxy:
        env["https_proxy"] = proxy
        env["http_proxy"] = proxy
    return env


def unpushed_count():
    try:
        value = git("rev-list", "--count", "HEAD", "--not", "--remotes=origin")
    except SyncError:
        return 0
    return int(value or 0)


def commit_and_push(summary, dry_run):
    if dry_run:
        if git("status", "--porcelain", "--", "notes"):
            log(f"dry-run: would commit {summary}")
        return
    status = git("status", "--porcelain", "--", "notes")
    if status:
        git("add", "-A", "--", "notes")
        staged = git("diff", "--cached", "--name-only")
        if staged:
            git(
                "commit",
                "-m",
                f"sync(qwennote): {summary}",
                "-m",
                "Guides-Reviewed: unchanged, because generated QwenNote data only",
                "--",
                "notes",
            )
    if unpushed_count() > 0:
        try:
            git("push", "-u", "origin", "main", env = push_environment())
        except SyncError as error:
            log(f"push pending: {error}")


def prune_empty_dirs(start):
    current = start
    while current != NOTES_DIR and current != REPO:
        try:
            current.rmdir()
        except OSError:
            break
        current = current.parent


def sync(full = False, dry_run = False, wait_lock = False):
    if not REPO.is_dir():
        raise SyncError(f"repository directory not found: {REPO}")
    STATE_DIR.mkdir(mode = 0o700, parents = True, exist_ok = True)
    lock = LOCK_PATH.open("w")
    manual_lock = None
    if wait_lock:
        manual_lock = MANUAL_LOCK_PATH.open("w")
        try:
            fcntl.flock(manual_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            manual_lock.close()
            lock.close()
            return
    try:
        flags = fcntl.LOCK_EX if wait_lock else fcntl.LOCK_EX | fcntl.LOCK_NB
        fcntl.flock(lock, flags)
    except BlockingIOError:
        lock.close()
        if manual_lock:
            manual_lock.close()
        return
    try:
        if not dry_run:
            write_status(running = True, startedAt = now_millis(), error = None)
        credentials = load_credentials()
        if time.time() >= credentials.get("expires_at", 0):
            refresh_credentials(credentials)
        client = MCPClient()
        notes = list_all_notes(client)
        _, tags = tag_map(client)
        state = read_json(STATE_PATH, {"version": 1, "format_version": FORMAT_VERSION, "notes": {}})
        if state.get("format_version") != FORMAT_VERSION:
            full = True
            if not dry_run:
                state["format_version"] = FORMAT_VERSION
        entries = state.setdefault("notes", {})
        disk = scan_notes_on_disk()
        now = time.time()
        completed = [note for note in notes if note.get("status") == COMPLETED_STATUS]
        added = updated = removed = 0
        ready_notes = []
        for note in completed:
            uuid = note.get("uuid")
            if not uuid:
                continue
            note_tags = tags.get(uuid, [])
            fingerprint = fingerprint_for(note, note_tags)
            entry = entries.get(uuid) or {}
            old_paths = list(entry.get("paths") or [])
            if not old_paths:
                if entry.get("path"):
                    old_paths = [entry["path"]]
                elif uuid in disk:
                    old_paths = list(disk[uuid])
            files_missing = not old_paths or any(not (REPO / path).exists() for path in old_paths)
            stored_title = entry.get("title") or note.get("title") or ""
            expected_paths = {str(path) for path in note_relative_paths(note, stored_title, note_tags)}
            paths_changed = bool(old_paths) and set(old_paths) != expected_paths
            details_at = entry.get("details_at", 0)
            refresh_due = now - details_at >= DETAIL_REFRESH_SECONDS
            if entry.get("summary_status") == "pending":
                refresh_due = refresh_due or now - details_at >= PENDING_SUMMARY_RETRY_SECONDS
            if entry.get("transcript_status") == "unavailable":
                refresh_due = now - details_at >= TRANSCRIPT_RETRY_SECONDS
            changed = full or files_missing or paths_changed or entry.get("fingerprint") != fingerprint or refresh_due
            if not changed:
                continue
            try:
                details = fetch_details(client, uuid)
            except SyncError as error:
                log(f"{uuid}: detail fetch failed: {error}")
                continue
            if details.get("transcript_error"):
                log(f"{uuid}: transcript unavailable: {details['transcript_error']}")
            title = details.get("title") or note.get("title") or ""
            new_paths = [str(path) for path in note_relative_paths(note, title, note_tags)]
            text = build_markdown(note, details)
            content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            content_changed = entry.get("content_hash") != content_hash
            for relative in new_paths:
                destination = REPO / relative
                if not content_changed and destination.exists():
                    continue
                existed = destination.exists()
                if not dry_run:
                    destination.parent.mkdir(parents = True, exist_ok = True)
                    tmp = destination.with_suffix(".md.tmp")
                    tmp.write_text(text, encoding = "utf-8")
                    tmp.replace(destination)
                if existed:
                    updated += 1
                else:
                    added += 1
            new_set = set(new_paths)
            for old_relative in old_paths:
                if old_relative in new_set:
                    continue
                old_absolute = REPO / old_relative
                if old_absolute.exists():
                    if not dry_run:
                        old_absolute.unlink()
                        prune_empty_dirs(old_absolute.parent)
                    removed += 1
            entries[uuid] = {
                "paths": sorted(new_paths),
                "content_hash": content_hash,
                "fingerprint": fingerprint,
                "details_at": now,
                "summary_status": "ready" if details.get("has_summary") and (details.get("summary") or "").strip() else "pending",
                "transcript_status": "unavailable" if details.get("transcript_error") else "available",
                "title": title,
            }
            ready_notes.append((uuid, entries[uuid]["summary_status"]))
        if not dry_run:
            write_json_atomic(STATE_PATH, state, mode = 0o600)
        changed_total = added + updated + removed
        if changed_total:
            summary = f"{added} added, {updated} updated, {removed} removed"
            commit_and_push(summary, dry_run)
            log(f"synced: {summary}")
        else:
            commit_and_push("", dry_run)
        pending = [uuid for uuid, status in ready_notes if status == "pending"]
        if pending and full:
            timeout = dt.datetime.fromtimestamp(max(entries[uuid]["details_at"] for uuid in pending), SHANGHAI).isoformat(timespec = "seconds")
            log(f"pending summaries: {len(pending)} (last checked {timeout})")
        if not dry_run:
            finished = now_millis()
            write_status(
                running = False,
                ok = True,
                error = None,
                lastAttemptAt = finished,
                lastSuccessAt = finished,
                intervalSeconds = load_config()["sync_interval_seconds"],
                added = added,
                updated = updated,
                removed = removed,
                **status_counts(entries),
            )
    finally:
        lock.close()
        if manual_lock:
            manual_lock.close()


# %% CLI


def run_loop():
    while True:
        started = time.time()
        try:
            sync()
        except Exception as error:
            record_failure(error)
            log(f"error: {error}")
        interval = load_config()["sync_interval_seconds"]
        elapsed = time.time() - started
        time.sleep(max(0.0, interval - elapsed))


def main():
    parser = argparse.ArgumentParser(description = __doc__, formatter_class = argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest = "command", required = True)
    sub.add_parser("auth", help = "authorize QwenNote sync in the browser")
    sub.add_parser("run", help = "loop sync forever, sleeping sync_interval_seconds from config.json")
    sync_parser = sub.add_parser("sync", help = "sync QwenNote notes into the local repository")
    sync_parser.add_argument("--full", action = "store_true", help = "refetch every note's details")
    sync_parser.add_argument("--dry-run", action = "store_true", help = "do not write files or commit")
    sync_parser.add_argument("--wait", action = "store_true", help = "wait for the lock instead of skipping")
    args = parser.parse_args()
    try:
        if args.command == "auth":
            authorize()
        elif args.command == "run":
            run_loop()
        else:
            sync(full = args.full, dry_run = args.dry_run, wait_lock = args.wait)
    except SyncError as error:
        record_failure(error)
        log(f"error: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
