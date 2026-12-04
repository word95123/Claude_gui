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
from urllib.parse import parse_qs, urlparse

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

RUNS = {}            # run_id -> Popen
RUNS_LOCK = threading.Lock()
CONFIG = {"token": None, "cwd": os.getcwd()}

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

    def _file(self, path, ctype):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return self._json(404, {"error": "not found"})
        self.send_response(200)
        self.send_header("Content-Type", ctype)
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
            return self._json(200, {"cwd": CONFIG["cwd"], "claude": CLAUDE,
                                    "platform": sys.platform})
        if path == "/api/chats":
            return self._json(200, {"chats": list_chats()})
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
            name = os.path.basename(path[len("/uploads/"):])
            ext = os.path.splitext(name)[1].lower()
            ctype = {v: k for k, v in IMAGE_EXT.items()}.get(ext, "application/octet-stream")
            return self._file(os.path.join(UPLOADS, name), ctype)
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
        m = re.match(r"data:(image/[\w.+-]+);base64,(.*)$", body.get("data", ""), re.S)
        if not m or m.group(1) not in IMAGE_EXT:
            return self._json(400, {"error": "只支援 png / jpg / gif / webp / bmp 圖片"})
        raw = base64.b64decode(m.group(2))
        if len(raw) > MAX_UPLOAD:
            return self._json(400, {"error": "圖片超過 20MB"})
        stem = re.sub(r"[^\w\-]+", "_", os.path.splitext(body.get("name") or "image")[0])[:40] or "image"
        name = "%s_%s_%s%s" % (time.strftime("%Y%m%d_%H%M%S"), uuid.uuid4().hex[:6], stem, IMAGE_EXT[m.group(1)])
        with open(os.path.join(UPLOADS, name), "wb") as f:
            f.write(raw)
        self._json(200, {"name": name, "url": "/uploads/" + name, "path": os.path.join(UPLOADS, name)})

    def chat(self, body):
        run_id = str(body.get("run_id") or uuid.uuid4())
        mode = body.get("mode", "claude")
        message = (body.get("message") or "").strip()
        images = [os.path.join(UPLOADS, os.path.basename(n)) for n in body.get("images") or []]
        images = [p for p in images if os.path.isfile(p)]
        cwd = (body.get("cwd") or "").strip() or CONFIG["cwd"]
        if not os.path.isdir(cwd):
            return self._json(400, {"error": "工作目錄不存在: %s" % cwd})
        if not message and not images:
            return self._json(400, {"error": "沒有內容"})

        env = os.environ.copy()
        for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):
            env.pop(k, None)  # 避免被判定為巢狀 session

        if mode == "shell":
            if not message:
                return self._json(400, {"error": "Shell 模式需要輸入指令"})
            if IS_WIN:
                prefix = "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;$OutputEncoding=[System.Text.Encoding]::UTF8;"
                if images:
                    prefix += "$IMAGES=@(%s);" % ",".join("'%s'" % p.replace("'", "''") for p in images)
                cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", prefix + message]
            else:
                cmd = ["bash", "-lc", message]
                if images:
                    env["IMAGES"] = os.pathsep.join(images)
            stdin_data = None
        else:
            if not CLAUDE:
                return self._json(500, {"error": "找不到 claude 指令，請確認已安裝 Claude Code 並在 PATH 中"})
            prompt = message
            if images:
                prompt += "\n\n[使用者附上了以下圖片，請用 Read 工具讀取查看]\n" + "\n".join("- " + p for p in images)
            cmd = [CLAUDE, "-p", "--output-format", "stream-json", "--verbose",
                   "--include-partial-messages", "--add-dir", UPLOADS]
            pm = body.get("permission_mode") or "default"
            if pm in PERMISSION_MODES and pm != "default":
                cmd += ["--permission-mode", pm]
            model = (body.get("model") or "").strip()
            if model and re.match(r"^[\w.\-\[\]]+$", model):
                cmd += ["--model", model]
            sid = body.get("session_id") or ""
            if re.match(r"^[0-9a-fA-F\-]{8,}$", sid):
                cmd += ["--resume", sid]
            stdin_data = prompt.encode("utf-8")

        try:
            proc = subprocess.Popen(cmd, cwd=cwd, env=env, bufsize=0,
                                    stdin=subprocess.PIPE if stdin_data is not None else subprocess.DEVNULL,
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT if mode == "shell" else subprocess.PIPE,
                                    creationflags=NO_WINDOW)
        except Exception as e:
            return self._json(500, {"error": "啟動失敗: %s" % e})

        with RUNS_LOCK:
            RUNS[run_id] = proc
        self.log_message("run %s [%s] cwd=%s", run_id[:8], mode, cwd)
        self._sse_start()

        stderr_buf = []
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

        try:
            self._sse({"type": "start", "run_id": run_id, "cwd": cwd})
            if mode == "shell":
                dec = codecs.getincrementaldecoder("utf-8")("replace")
                while True:
                    chunk = proc.stdout.read(4096)
                    if not chunk:
                        break
                    text = dec.decode(chunk)
                    if text:
                        self._sse({"type": "output", "text": text})
                if images:
                    self._sse({"type": "output", "text": "\n(圖片路徑在變數 $IMAGES 中)\n"})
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
            kill_tree(proc)
        finally:
            with RUNS_LOCK:
                RUNS.pop(run_id, None)
            if proc.poll() is None:
                kill_tree(proc)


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
    httpd = ThreadingHTTPServer((a.host, a.port), Handler)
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
