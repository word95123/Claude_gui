#!/usr/bin/env python3
"""Claude GUI - 類似 claude.ai 的本機網頁介面，把文字/圖片送到本機 command line 執行。

只用 Python 標準函式庫 (3.8+)。
  python server.py                    # http://127.0.0.1:4041
  python server.py --host 0.0.0.0 --token mysecret   # 開放區網存取 (務必設 token)
"""
import argparse
import base64
import codecs
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(BASE, "static")
UPLOADS = os.path.join(BASE, "uploads")
HISTORY = os.path.join(BASE, "history")   # 對話紀錄: history/<chat_id>.json
os.makedirs(UPLOADS, exist_ok=True)
os.makedirs(HISTORY, exist_ok=True)

IS_WIN = os.name == "nt"
NO_WINDOW = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW
CLAUDE = shutil.which("claude")
PERMISSION_MODES = {"default", "acceptEdits", "bypassPermissions", "plan"}
IMAGE_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif",
             "image/webp": ".webp", "image/bmp": ".bmp"}
MAX_UPLOAD = 20 * 1024 * 1024


def is_image(name):
    return os.path.splitext(name)[1].lower() in IMAGE_EXT.values()


# ---------- 文件轉文字 ----------
# Claude 的 Read 工具讀不了 Word 這類二進位文件，上傳時先轉出一份 <檔名>.txt 給它讀
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WORD_COM_EXT = {".doc", ".rtf", ".odt"}   # 需要 Word (COM) 才能轉的格式
WORD_COM_PS = r"""
$ErrorActionPreference = 'Stop'
$w = New-Object -ComObject Word.Application
try {
  $w.Visible = $false; $w.DisplayAlerts = 0
  $d = $w.Documents.Open($env:CG_SRC, $false, $true, $false)
  try { [IO.File]::WriteAllText($env:CG_DST, $d.Content.Text, (New-Object Text.UTF8Encoding $false)) }
  finally { $d.Close(0) }
} finally { $w.Quit() }
"""


def text_path(path):
    return path + ".txt"


def docx_text(path):
    import xml.etree.ElementTree as ET
    import zipfile
    with zipfile.ZipFile(path) as z:
        info = z.getinfo("word/document.xml")
        if info.file_size > 50 * 1024 * 1024:
            raise ValueError("document.xml 太大")
        root = ET.fromstring(z.read(info))
    lines = []
    for para in root.iter(WORD_NS + "p"):
        buf = []
        for el in para.iter():
            if el.tag == WORD_NS + "t":
                buf.append(el.text or "")
            elif el.tag == WORD_NS + "tab":
                buf.append("\t")
            elif el.tag in (WORD_NS + "br", WORD_NS + "cr"):
                buf.append("\n")
        lines.append("".join(buf))
    return "\n".join(lines)


def _dec(b):
    """子行程輸出：先試 UTF-8，不行就用系統編碼 (Windows PowerShell 5.1 的錯誤訊息是 cp950 之類)"""
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("mbcs" if IS_WIN else "latin-1", "replace")


def word_com_text(path):
    if not IS_WIN:
        raise RuntimeError("需要 Windows 上的 Microsoft Word")
    dst = text_path(path) + ".tmp"
    env = dict(os.environ, CG_SRC=path, CG_DST=dst)
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", WORD_COM_PS],
                           env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=90, creationflags=NO_WINDOW)
        if r.returncode != 0 or not os.path.isfile(dst):
            err = (_dec(r.stderr) + "\n" + _dec(r.stdout)).strip()
            err = next((ln.strip() for ln in err.splitlines() if ln.strip()), "")   # PowerShell 錯誤的第一行就是訊息本身
            raise RuntimeError("Word 轉換失敗：%s" % (err[:300] or "未知錯誤 (這台電腦可能沒有安裝 Word)"))
        with open(dst, encoding="utf-8") as f:
            return f.read().replace("\r\x07", "\t").replace("\x07", "").replace("\r", "\n").replace("\x0b", "\n")
    finally:
        try:
            os.remove(dst)
        except OSError:
            pass


def extract_text(path):
    """把文件轉成文字存到 <path>.txt。回傳 (txt 路徑, 錯誤訊息)；不需要轉換的檔案回傳 (None, None)"""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".docx":
            text = docx_text(path)
        elif ext in WORD_COM_EXT:
            text = word_com_text(path)
        else:
            return None, None
    except Exception as e:   # 檔案損毀、沒裝 Word… 都不影響上傳本身
        return None, str(e) or e.__class__.__name__
    out = text_path(path)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text.strip() + "\n")
    return out, None

RUNS = {}            # run_id -> Popen
RUNS_LOCK = threading.Lock()
STOPPED = set()      # 使用者按了停止的 run_id (圖形模式在兩個階段之間會檢查)

# ---------- 圖形模式 (多 agent) ----------
AGENTS_FILE = os.path.join(BASE, "agents.json")   # 每次請求都重新讀取，改完不用重開
AGENT_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
FALLBACK_AGENTS = {
    "router": {"name": "主要 agent", "model": ""},
    "agents": [{"id": "general", "name": "一般助理", "icon": "💬",
                "description": "任何問題", "instructions": "你是一般助理。"}],
}
ROUTER_PROMPT = """你是「主要 agent」(路由器)。你的唯一工作是判斷下面這則使用者訊息最適合交給哪一個 agent 處理，不要回答訊息本身，也不要使用任何工具。

可用的 agent：
{agents}

只輸出一個 JSON 物件，不要有任何其他文字或 markdown：
{{"agent": "<agent id>", "reason": "<為什麼選它，一句話>", "task": "<給該 agent 的交辦說明，一到兩句>"}}

使用者訊息：
<<<
{message}
>>>{images}"""


def load_agents():
    try:
        with open(AGENTS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        agents = [a for a in data.get("agents") or []
                  if isinstance(a, dict) and AGENT_ID.fullmatch(str(a.get("id", "")))]
        # {BASE} 代表專案目錄 (用 / 分隔)，讓 agents.json 可以引用 tools/ 底下的工具而不寫死路徑
        base = BASE.replace("\\", "/")
        for a in agents:
            if isinstance(a.get("instructions"), str):
                a["instructions"] = a["instructions"].replace("{BASE}", base)
            tools = a.get("allowed_tools")
            a["allowed_tools"] = [t.replace("{BASE}", base) for t in tools if isinstance(t, str) and t.strip()] \
                if isinstance(tools, list) else []
        if agents:
            return {"router": data.get("router") or {}, "agents": agents}
    except (OSError, ValueError) as e:
        sys.stderr.write("agents.json 讀取失敗，使用預設: %s\n" % e)
    return FALLBACK_AGENTS


def safe_model(m):
    m = (m or "").strip()
    return m if m and re.match(r"^[\w.\-\[\]]+$", m) else ""
CONFIG = {"token": None, "cwd": os.getcwd()}
# 前端用 API_VERSION 判斷後端是否夠新；STARTED_MTIME 用來偵測 server.py 改過但還沒重啟
API_VERSION = 2
# Claude Code 登入 (OAuth) 失效時的錯誤訊息，例如 "Failed to authenticate: OAuth session expired and could not be refreshed"
AUTH_ERROR = re.compile(r"failed to authenticate|oauth|not logged in|please run /login|invalid api key", re.I)
STARTED_MTIME = os.path.getmtime(os.path.abspath(__file__))

# ---------- 對話紀錄 (伺服器端) ----------
CHAT_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
HISTORY_LOCK = threading.Lock()   # Windows 上 os.replace 遇到開啟中的檔案會失敗，讀寫都要上鎖


def chat_path(cid):
    return os.path.join(HISTORY, cid + ".json") if cid and CHAT_ID.fullmatch(cid) else None


def list_chats():
    out = []
    with HISTORY_LOCK:
        for fn in os.listdir(HISTORY):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(HISTORY, fn), encoding="utf-8") as f:
                    c = json.load(f)
            except (OSError, ValueError):
                continue
            out.append({"id": fn[:-5], "title": c.get("title") or "", "mode": c.get("mode") or "claude",
                        "updated": c.get("updated") or 0})
    out.sort(key=lambda c: c["updated"], reverse=True)
    return out


def read_chat(cid):
    p = chat_path(cid)
    if not p:
        return None
    with HISTORY_LOCK:
        try:
            with open(p, "rb") as f:
                return f.read()
        except OSError:
            return None


def write_chat(cid, chat):
    p = chat_path(cid)
    chat["id"] = cid
    tmp = p + ".tmp"
    with HISTORY_LOCK:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(chat, f, ensure_ascii=False)
        os.replace(tmp, p)


def delete_chat(cid):
    p = chat_path(cid)
    with HISTORY_LOCK:
        try:
            os.remove(p)
            return True
        except OSError:
            return False


# ---------- Claude 用量 (/usage) ----------
USAGE_LINE = re.compile(r"^\s*(.+?):\s*(\d+(?:\.\d+)?)%\s*used(?:\s*\S\s*resets\s+(.+?))?\s*$", re.I)
USAGE_CACHE = {"at": 0, "data": None}
USAGE_LOCK = threading.Lock()
USAGE_TTL = 60   # 秒；每次查詢都要啟動 claude，所以短時間內重複查詢直接用快取


def claude_usage(force=False):
    """執行 `claude -p /usage` (本機指令，不會呼叫模型、不花錢) 並解析出各項用量百分比"""
    with USAGE_LOCK:
        if not force and USAGE_CACHE["data"] and time.time() - USAGE_CACHE["at"] < USAGE_TTL:
            return USAGE_CACHE["data"]
        if not CLAUDE:
            return {"error": "找不到 claude 指令"}
        try:
            r = subprocess.run([CLAUDE, "-p", "/usage"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=60, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired:
            return {"error": "查詢逾時"}
        except OSError as e:
            return {"error": "無法執行 claude: %s" % e}
        text = r.stdout.decode("utf-8", "replace").replace("\r\n", "\n").strip()
        if r.returncode != 0 or not text:
            return {"error": (r.stderr.decode("utf-8", "replace").strip() or text or "查詢失敗")[:500]}
        limits = []
        for line in text.split("\n"):
            m = USAGE_LINE.match(line)
            if m:
                limits.append({"label": m.group(1).strip(), "percent": float(m.group(2)),
                               "resets": (m.group(3) or "").strip()})
        data = {"limits": limits, "text": text, "fetched": int(time.time() * 1000)}
        USAGE_CACHE.update(at=time.time(), data=data)
        return data


def kill_tree(proc):
    if proc.poll() is not None:
        return
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=NO_WINDOW)
        else:
            proc.kill()
    except Exception:
        pass


class ClientGone(Exception):
    pass


class Handler(BaseHTTPRequestHandler):
    server_version = "ClaudeGUI/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    # ---------- helpers ----------
    def _authorized(self):
        tok = CONFIG["token"]
        if not tok:
            return True
        q = parse_qs(urlparse(self.path).query)
        return self.headers.get("X-Token") == tok or q.get("token", [None])[0] == tok

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path, ctype, download=False):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return self._json(404, {"error": "not found"})
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("X-Content-Type-Options", "nosniff")
        if download:   # 非圖片的上傳檔一律下載，避免上傳的 html/svg 在本站執行
            self.send_header("Content-Disposition", "attachment")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD * 2:
            raise ValueError("payload too large")
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}")

    def _sse_start(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()

    def _sse(self, obj):
        try:
            self.wfile.write(("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8"))
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            raise ClientGone()

    # ---------- routes ----------
    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._file(os.path.join(STATIC, "index.html"), "text/html; charset=utf-8")
        if not self._authorized():
            return self._json(401, {"error": "unauthorized"})
        if path == "/api/config":
            try:
                stale = os.path.getmtime(os.path.abspath(__file__)) != STARTED_MTIME
            except OSError:
                stale = False
            return self._json(200, {"cwd": CONFIG["cwd"], "claude": CLAUDE,
                                    "platform": sys.platform, "api": API_VERSION, "stale": stale})
        if path == "/api/chats":
            return self._json(200, {"chats": list_chats()})
        if path == "/api/agents":
            return self._json(200, load_agents())
        if path == "/api/usage":
            force = parse_qs(urlparse(self.path).query).get("refresh") == ["1"]
            data = claude_usage(force)
            return self._json(502 if "error" in data else 200, data)
        if path.startswith("/api/chats/"):
            data = read_chat(path[len("/api/chats/"):])
            if data is None:
                return self._json(404, {"error": "找不到對話"})
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            return self.wfile.write(data)
        if path.startswith("/uploads/"):
            name = os.path.basename(unquote(path[len("/uploads/"):]))
            ext = os.path.splitext(name)[1].lower()
            ctype = {v: k for k, v in IMAGE_EXT.items()}.get(ext, "application/octet-stream")
            return self._file(os.path.join(UPLOADS, name), ctype, download=not is_image(name))
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._authorized():
            return self._json(401, {"error": "unauthorized"})
        path = urlparse(self.path).path
        try:
            body = self._body()
        except Exception as e:
            return self._json(400, {"error": "bad request: %s" % e})
        if path == "/api/upload":
            return self.upload(body)
        if path == "/api/stop":
            with RUNS_LOCK:
                proc = RUNS.get(body.get("run_id"))
                if proc:
                    STOPPED.add(body.get("run_id"))
            if proc:
                kill_tree(proc)
            return self._json(200, {"ok": bool(proc)})
        if path == "/api/chat":
            return self.chat(body)
        self._json(404, {"error": "not found"})

    def do_PUT(self):   # 儲存一則對話: PUT /api/chats/<id>
        if not self._authorized():
            return self._json(401, {"error": "unauthorized"})
        path = urlparse(self.path).path
        if not path.startswith("/api/chats/"):
            return self._json(404, {"error": "not found"})
        cid = path[len("/api/chats/"):]
        if not chat_path(cid):
            return self._json(400, {"error": "chat id 不合法"})
        try:
            body = self._body()
        except Exception as e:
            return self._json(400, {"error": "bad request: %s" % e})
        if not isinstance(body, dict) or not isinstance(body.get("messages"), list):
            return self._json(400, {"error": "格式錯誤"})
        try:
            write_chat(cid, body)
        except OSError as e:
            return self._json(500, {"error": "寫入失敗: %s" % e})
        self._json(200, {"ok": True})

    def do_DELETE(self):   # 刪除對話: DELETE /api/chats/<id>
        if not self._authorized():
            return self._json(401, {"error": "unauthorized"})
        path = urlparse(self.path).path
        cid = path[len("/api/chats/"):] if path.startswith("/api/chats/") else ""
        if not chat_path(cid):
            return self._json(400, {"error": "chat id 不合法"})
        self._json(200, {"ok": delete_chat(cid)})

    def upload(self, body):
        """上傳任何檔案 (base64 data URL)。圖片用 MIME 決定副檔名，其他檔案保留原本的副檔名"""
        m = re.match(r"data:([^;,]*)(?:;[^,;]*)*;base64,(.*)$", body.get("data", ""), re.S)
        if not m:
            return self._json(400, {"error": "上傳格式錯誤"})
        try:
            raw = base64.b64decode(m.group(2), validate=False)
        except (ValueError, TypeError):
            return self._json(400, {"error": "檔案內容解碼失敗"})
        if len(raw) > MAX_UPLOAD:
            return self._json(400, {"error": "檔案超過 %dMB" % (MAX_UPLOAD // 1024 // 1024)})
        orig = os.path.basename(str(body.get("name") or "file"))
        base, ext = os.path.splitext(orig)
        mime = m.group(1).lower()
        if mime in IMAGE_EXT:
            ext = IMAGE_EXT[mime]
        else:
            ext = ext.lower() if re.fullmatch(r"\.[A-Za-z0-9]{1,10}", ext) else ".bin"
        stem = re.sub(r"[^\w\-]+", "_", base)[:40].strip("_") or "file"
        name = "%s_%s_%s%s" % (time.strftime("%Y%m%d_%H%M%S"), uuid.uuid4().hex[:6], stem, ext)
        path = os.path.join(UPLOADS, name)
        with open(path, "wb") as f:
            f.write(raw)
        txt, txt_err = (None, None) if is_image(name) else extract_text(path)
        self._json(200, {"name": name, "url": "/uploads/" + name, "path": path,
                         "kind": "image" if is_image(name) else "file", "size": len(raw), "orig": orig,
                         "text": bool(txt), "text_error": txt_err})

    def chat(self, body):
        run_id = str(body.get("run_id") or uuid.uuid4())
        mode = body.get("mode", "claude")
        message = (body.get("message") or "").strip()
        # 附件：舊版前端用 images，新版用 files (圖片和一般檔案都放這裡)
        names = [os.path.basename(str(n)) for n in (body.get("images") or []) + (body.get("files") or [])]
        attachments = [p for p in dict.fromkeys(os.path.join(UPLOADS, n) for n in names if n) if os.path.isfile(p)]
        images = [p for p in attachments if is_image(p)]
        files = [p for p in attachments if not is_image(p)]
        cwd = (body.get("cwd") or "").strip() or CONFIG["cwd"]
        if not os.path.isdir(cwd):
            return self._json(400, {"error": "工作目錄不存在: %s" % cwd})
        if not message and not attachments:
            return self._json(400, {"error": "沒有內容"})

        env = os.environ.copy()
        for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):
            env.pop(k, None)  # 避免被判定為巢狀 session

        if mode == "shell":
            if not message:
                return self._json(400, {"error": "Shell 模式需要輸入指令"})
            if IS_WIN:
                prefix = "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;$OutputEncoding=[System.Text.Encoding]::UTF8;"
                ps_list = lambda ps: "@(%s)" % ",".join("'%s'" % p.replace("'", "''") for p in ps)
                if attachments:   # $IMAGES：圖片；$FILES：所有附件
                    prefix += "$IMAGES=%s;$FILES=%s;" % (ps_list(images), ps_list(attachments))
                cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", prefix + message]
            else:
                cmd = ["bash", "-lc", message]
                if attachments:
                    env["IMAGES"] = os.pathsep.join(images)
                    env["FILES"] = os.pathsep.join(attachments)
            stdin_data = None
        else:
            if not CLAUDE:
                return self._json(500, {"error": "找不到 claude 指令，請確認已安裝 Claude Code 並在 PATH 中"})
            prompt = message
            if images:
                prompt += "\n\n[使用者附上了以下圖片，請用 Read 工具讀取查看]\n" + "\n".join("- " + p for p in images)
            if files:
                lines = []
                for fp in files:
                    tp = text_path(fp)
                    lines.append("- %s%s" % (fp, "\n  (已轉成純文字，請用 Read 讀這個檔：%s)" % tp
                                              if os.path.isfile(tp) else ""))
                prompt += ("\n\n[使用者附上了以下檔案，請依檔案類型讀取內容 (文字檔、PDF 可用 Read 工具)]\n"
                           + "\n".join(lines))
            # 圖形模式要等主要 agent 選好 agent 才知道要怎麼執行
            cmd = None if mode == "graph" else self.claude_cmd(body, body.get("session_id"))
            stdin_data = prompt.encode("utf-8")

        self.log_message("run %s [%s] cwd=%s", run_id[:8], mode, cwd)
        self._sse_start()
        proc = None
        stderr_buf = []
        try:
            self._sse({"type": "start", "run_id": run_id, "cwd": cwd})

            if mode == "graph":
                cfg = load_agents()
                direct = next((a for a in cfg["agents"] if a["id"] == body.get("target_agent")), None)
                if direct:   # 使用者在圖上點了某個 agent → 直接交給它，不經過主要 agent
                    pick = {"agent": direct, "reason": "使用者直接指定", "task": "使用者直接對你說話",
                            "fallback": False, "cost": None, "duration_ms": 0}
                else:
                    self._sse({"type": "route_start", "router": cfg["router"].get("name") or "主要 agent"})
                    pick = self.route(run_id, cfg, message, images, files, body, cwd, env)
                    if pick is None:   # 判斷階段被停止
                        self._sse({"type": "exit", "code": -1})
                        return
                    if "error" in pick:   # 主要 agent 執行失敗 (例如 Claude 登入失效)
                        self._sse({"type": "route", "agent": "", "name": "", "icon": "", "reason": "", "task": "",
                                   "fallback": False, "cost": None, "duration_ms": 0, "direct": False,
                                   "failed": True})
                        self._sse({"type": "stderr", "text": pick["error"]})
                        self._sse({"type": "exit", "code": 1})
                        return
                agent = pick["agent"]
                self._sse({"type": "route", "agent": agent["id"], "name": agent.get("name") or agent["id"],
                           "icon": agent.get("icon") or "", "reason": pick["reason"], "task": pick["task"],
                           "fallback": pick["fallback"], "cost": pick["cost"], "duration_ms": pick["duration_ms"],
                           "direct": bool(direct)})
                if run_id in STOPPED:
                    self._sse({"type": "exit", "code": -1})
                    return
                sessions = body.get("agent_sessions") if isinstance(body.get("agent_sessions"), dict) else {}
                cmd = self.claude_cmd(body, sessions.get(agent["id"]), agent)
                stdin_data = self.agent_prompt(agent, pick["task"], prompt).encode("utf-8")

            try:
                proc = subprocess.Popen(cmd, cwd=cwd, env=env, bufsize=0,
                                        stdin=subprocess.PIPE if stdin_data is not None else subprocess.DEVNULL,
                                        stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT if mode == "shell" else subprocess.PIPE,
                                        creationflags=NO_WINDOW)
            except Exception as e:
                self._sse({"type": "stderr", "text": "啟動失敗: %s" % e})
                self._sse({"type": "exit", "code": -1})
                return
            with RUNS_LOCK:
                RUNS[run_id] = proc

            if stdin_data is not None:
                def feed():
                    try:
                        proc.stdin.write(stdin_data)
                        proc.stdin.close()
                    except OSError:
                        pass
                threading.Thread(target=feed, daemon=True).start()
            if proc.stderr:
                def drain():
                    for line in iter(proc.stderr.readline, b""):
                        stderr_buf.append(line.decode("utf-8", "replace"))
                threading.Thread(target=drain, daemon=True).start()

            if mode == "shell":
                dec = codecs.getincrementaldecoder("utf-8")("replace")
                while True:
                    chunk = proc.stdout.read(4096)
                    if not chunk:
                        break
                    text = dec.decode(chunk)
                    if text:
                        self._sse({"type": "output", "text": text})
                if attachments:
                    self._sse({"type": "output", "text": "\n(附件路徑在變數 $FILES 中，圖片另外在 $IMAGES)\n"})
            else:
                for line in iter(proc.stdout.readline, b""):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line.decode("utf-8", "replace"))
                    except ValueError:
                        self._sse({"type": "stderr", "text": line.decode("utf-8", "replace")})
                        continue
                    self._sse({"type": "claude", "data": obj})
            code = proc.wait()
            time.sleep(0.05)
            if stderr_buf and code != 0:
                self._sse({"type": "stderr", "text": "".join(stderr_buf)[-4000:]})
            self._sse({"type": "exit", "code": code})
        except ClientGone:
            pass
        finally:
            with RUNS_LOCK:
                current = RUNS.pop(run_id, None)
                STOPPED.discard(run_id)
            for p in (proc, current):
                if p is not None and p.poll() is None:
                    kill_tree(p)

    def claude_cmd(self, body, sid, agent=None):
        cmd = [CLAUDE, "-p", "--output-format", "stream-json", "--verbose",
               "--include-partial-messages", "--add-dir", UPLOADS]
        pm = body.get("permission_mode") or "default"
        if pm in PERMISSION_MODES and pm != "default":
            cmd += ["--permission-mode", pm]
        model = safe_model((agent or {}).get("model")) or safe_model(body.get("model"))
        if model:
            cmd += ["--model", model]
        if isinstance(sid, str) and re.match(r"^[0-9a-fA-F\-]{8,}$", sid):
            cmd += ["--resume", sid]
        for rule in (agent or {}).get("allowed_tools") or []:   # 這個 agent 專屬、不需確認就能用的工具
            cmd += ["--allowedTools", rule]
        return cmd

    @staticmethod
    def agent_prompt(agent, task, prompt):
        # 角色說明放在 prompt 裡 (經由 stdin)，避免多行文字走命令列參數 (Windows 的 claude.cmd 會出問題)
        return "[你的角色：%s]\n%s\n\n[主要 agent 的交辦說明]\n%s\n\n[使用者訊息]\n%s" % (
            agent.get("name") or agent["id"], agent.get("instructions") or "", task or "(無)", prompt)

    def route(self, run_id, cfg, message, images, files, body, cwd, env):
        """執行主要 agent，回傳 {agent, reason, task, ...}；被停止時回傳 None"""
        agents = cfg["agents"]
        router = cfg["router"]
        listing = "\n".join("- %s（%s）：%s" % (a["id"], a.get("name") or a["id"], a.get("description") or "")
                            for a in agents)
        prompt = ROUTER_PROMPT.format(agents=listing, message=message or "(沒有文字)",
                                      images="".join(
                                          ["\n(使用者另外附了 %d 張圖片)" % len(images)] if images else []) + "".join(
                                          ["\n(使用者另外附了 %d 個檔案：%s)" % (len(files), "、".join(
                                              os.path.splitext(f)[1] or "?" for f in files))] if files else []))
        cmd = [CLAUDE, "-p", "--output-format", "json", "--max-turns", "1"]
        model = safe_model(router.get("model")) or safe_model(body.get("model"))
        if model:
            cmd += ["--model", model]
        t0 = time.time()
        out, cost = b"", None
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, creationflags=NO_WINDOW)
            with RUNS_LOCK:
                RUNS[run_id] = proc
            try:
                out, _ = proc.communicate(prompt.encode("utf-8"), timeout=180)
            except subprocess.TimeoutExpired:
                kill_tree(proc)
                proc.communicate()
        except OSError as e:
            sys.stderr.write("router 啟動失敗: %s\n" % e)
        if run_id in STOPPED:
            return None

        pick, text = {}, ""
        try:
            res = json.loads(out.decode("utf-8", "replace"))
            text = res.get("result") or ""
            cost = res.get("total_cost_usd")
            if res.get("is_error") and AUTH_ERROR.search(text):
                # 登入失效時 agent 一定也會失敗，直接回報錯誤，不要假裝「判斷失敗改用預設 agent」
                return {"error": text.strip()}
        except (ValueError, AttributeError):
            text = out.decode("utf-8", "replace")
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                pick = json.loads(m.group(0))
            except ValueError:
                pick = {}
        if not isinstance(pick, dict):
            pick = {}
        by_id = {a["id"]: a for a in agents}
        agent = by_id.get(str(pick.get("agent", "")))
        fallback = agent is None
        if fallback:   # 判斷失敗 → 交給 router.fallback 指定的 agent，沒有就用最後一個
            agent = by_id.get(router.get("fallback")) or agents[-1]
        return {"agent": agent, "fallback": fallback, "cost": cost,
                "duration_ms": int((time.time() - t0) * 1000),
                "reason": str(pick.get("reason") or ("主要 agent 沒有給出有效的判斷，改用預設 agent" if fallback else "")),
                "task": str(pick.get("task") or "")}


def main():
    ap = argparse.ArgumentParser(description="Claude GUI web server")
    ap.add_argument("--host", default="127.0.0.1", help="綁定位址 (預設 127.0.0.1 只允許本機)")
    ap.add_argument("--port", type=int, default=4041)
    ap.add_argument("--token", default=os.environ.get("CLAUDE_GUI_TOKEN"), help="存取密碼 (開放區網時務必設定)")
    ap.add_argument("--cwd", default=os.getcwd(), help="預設工作目錄")
    a = ap.parse_args()
    CONFIG["token"] = a.token
    CONFIG["cwd"] = os.path.abspath(a.cwd)

    if a.host not in ("127.0.0.1", "localhost") and not a.token:
        print("!! 警告: 對外開放卻沒有設定 --token，任何連得到的人都能在這台電腦執行指令！")
    # Windows 上 SO_REUSEADDR 會讓多個 process 同時綁同一個 port，舊的 server 會默默搶走連線
    if os.name == "nt":
        ThreadingHTTPServer.allow_reuse_address = False
    try:
        httpd = ThreadingHTTPServer((a.host, a.port), Handler)
    except OSError as e:
        print("!! 無法綁定 %s:%d (%s)" % (a.host, a.port, e))
        print("!! 可能已有另一個 Claude GUI 在執行，請先關掉它或改用 --port")
        sys.exit(1)
    httpd.daemon_threads = True
    url = "http://%s:%d/" % ("127.0.0.1" if a.host == "0.0.0.0" else a.host, a.port)
    if a.token:
        url += "?token=" + a.token
    print("Claude GUI 啟動: %s" % url)
    print("claude 執行檔: %s" % (CLAUDE or "找不到 (只能用 Shell 模式)"))
    print("預設工作目錄: %s" % CONFIG["cwd"])
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
