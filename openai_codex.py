"""ChatGPT (GPT)：透過官方 Codex CLI 執行，可在工作目錄讀檔、改檔。只用 Python 標準函式庫。

兩種授權方式，由使用者在設定面板選擇，不會自動切換 (避免不知不覺產生 API 費用)：
  api           用 OpenAI API key，按用量計費。環境變數 OPENAI_API_KEY 優先，其次是 openai_key.txt
  subscription  用 ChatGPT 訂閱。登入由 `codex login` 自己處理，這裡只看登入狀態，不讀取、不保存憑證
"""
import glob
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.path.join(BASE, "openai_key.txt")            # 與 tools/openai_chat.py 共用
SETTINGS_FILE = os.path.join(BASE, "openai_settings.json")
# OPENAI_BASE_URL 只給測試用 (指向本機的模擬伺服器)
API = (os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
PREFIX = "gpt:"                 # 前端送來的 model 格式：gpt:<模型名稱>；空的 = Codex 預設模型
SESSION = "codex:"              # session id 加上前綴，才不會跟 Claude 的搞混
MODES = ("api", "subscription")
MODEL_NAME = re.compile(r"^[A-Za-z0-9][\w.\-]{0,99}$")
CHAT_MODEL = re.compile(r"^gpt-([5-9]|\d\d)")
NOT_CHAT = re.compile(r"audio|image|realtime|transcri|tts|search|chat|\d{4}-\d\d-\d\d", re.I)
# 網頁的「權限」選單 → Codex 的沙箱
SANDBOX = {"acceptEdits": "workspace-write", "bypassPermissions": "danger-full-access"}
# 中文 Windows 的 PowerShell 用 cp950 輸出，Codex 會讀成亂碼；唯讀沙箱又禁止 PowerShell 改編碼，所以請模型改用 cmd。
# 放在 prompt (stdin) 而不是命令列參數，避免引號與 & 的跳脫問題
UTF8_HINT = ("[系統說明：這台是中文 Windows，PowerShell 的輸出可能是亂碼。讀取文字檔或列出檔案時請用 "
             'cmd /c "chcp 65001>nul & type 檔案路徑" 或 cmd /c "chcp 65001>nul & dir"。不需要向使用者提起這段說明]\n\n')
# Codex 預設不把環境變數傳給 MCP server；AI 討論的審查者 (Gemini、Claude) 需要這些
MCP_ENV = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
           "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
STATUS_TTL, MODELS_TTL, LOGIN_TIMEOUT, USAGE_TTL = 60, 600, 600, 60
LOCK = threading.Lock()
USAGE_LOCK = threading.Lock()
_usage = {"at": 0, "data": None}   # 訂閱額度的快取
_status = {"at": 0, "value": ""}
_models = {"key": None, "at": 0, "data": []}
_login = {"proc": None, "url": "", "error": ""}
_totals = {}                    # thread id → 目前為止的累計用量


class CodexError(Exception):
    pass


def find_codex():
    exe = shutil.which("codex")
    if exe:
        return exe
    for d in os.environ.get("PATH", "").split(os.pathsep):   # winget 安裝的執行檔沒有改名成 codex.exe
        hit = glob.glob(os.path.join(glob.escape(d), "codex-*-pc-windows-msvc.exe")) if d else []
        if hit:
            return hit[0]
    return None


# ---------- 設定 ----------
def mode():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            m = json.load(f).get("mode")
    except (OSError, ValueError, AttributeError):
        m = None
    return m if m in MODES else "api"


def set_mode(m):
    if m not in MODES:
        raise CodexError("授權方式不正確")
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump({"mode": m}, f)


def key_info():
    """回傳 (key, 來源)；來源是 env / file / ''"""
    key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    if key:
        return key, "env"
    try:
        with open(KEY_FILE, encoding="utf-8-sig") as f:
            key = f.read().strip()
    except OSError:
        key = ""
    return (key, "file") if key else ("", "")


def save_key(key):
    """先向 OpenAI 驗證，成功才存檔；空字串 = 移除"""
    key = key.strip()
    if key_info()[1] == "env":
        raise CodexError("目前使用環境變數裡的 API key，請改環境變數後重新啟動伺服器")
    if not key:
        try:
            os.remove(KEY_FILE)
        except FileNotFoundError:
            pass
        return
    if not re.fullmatch(r"[\x21-\x7e]{10,300}", key):
        raise CodexError("API key 格式不正確，請確認有完整複製")
    list_models(key)
    fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(key + "\n")


def list_models(key):
    if _models["key"] == key and time.time() - _models["at"] < MODELS_TTL:
        return _models["data"]
    req = urllib.request.Request(API + "/models", headers={"Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            items = json.loads(r.read().decode("utf-8")).get("data") or []
    except urllib.error.HTTPError as e:   # 不附上原始訊息，裡面可能有部分的 key
        raise CodexError("OpenAI API key 無效或沒有權限 (HTTP %s)" % e.code if e.code in (401, 403)
                         else "OpenAI API 錯誤 (HTTP %s)，請稍後再試" % e.code)
    except (OSError, ValueError, AttributeError) as e:
        raise CodexError("無法連線到 OpenAI：%s" % (getattr(e, "reason", None) or e))
    names = {str(m.get("id") or "") for m in items if isinstance(m, dict)}
    data = sorted((n for n in names if CHAT_MODEL.match(n) and MODEL_NAME.match(n) and not NOT_CHAT.search(n)),
                  reverse=True)
    _models.update(key=key, at=time.time(), data=data)
    return data


# ---------- 訂閱登入 (全部交給 codex) ----------
def _clean_env():
    """拿掉 API key，確保訂閱模式不會改用 API 計費"""
    return {k: v for k, v in os.environ.items() if k.upper() not in ("OPENAI_API_KEY", "CODEX_API_KEY")}


def login_status(force=False):
    """'chatgpt' / 'apikey' (codex 用 key 登入，不算訂閱) / ''"""
    if not force and time.time() - _status["at"] < STATUS_TTL:
        return _status["value"]
    exe, value = find_codex(), ""
    if exe:
        try:
            r = subprocess.run([exe, "login", "status"], env=_clean_env(), stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20, creationflags=NO_WINDOW)
            text = r.stdout.decode("utf-8", "replace").lower()
            if r.returncode == 0:
                value = "chatgpt" if "chatgpt" in text else "apikey" if "api key" in text else ""
        except (OSError, subprocess.TimeoutExpired):
            pass
    _status.update(at=time.time(), value=value)
    return value


def logging_in():
    return _login["proc"] is not None and _login["proc"].poll() is None


def start_login():
    """執行 `codex login`：它會打開瀏覽器，授權完成後自己結束"""
    exe = find_codex()
    if not exe:
        raise CodexError("找不到 Codex CLI，請先安裝")
    with LOCK:
        if logging_in():
            return
        try:
            proc = subprocess.Popen([exe, "login"], env=_clean_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, creationflags=NO_WINDOW, start_new_session=os.name != "nt")
        except OSError as e:
            raise CodexError("無法啟動 Codex：%s" % e)
        _login.update(proc=proc, url="", error="")

    def watch():
        for line in iter(proc.stdout.readline, b""):
            m = re.search(r"https://auth\.openai\.com/\S+", line.decode("utf-8", "replace"))
            if m:                       # 瀏覽器沒有自動打開時，讓使用者自己點
                _login["url"] = m.group(0)
        proc.stdout.close()
        if proc.wait() != 0 and _login["proc"] is proc and not _login["error"]:
            _login["error"] = "登入沒有完成，請再試一次"
        _status["at"] = 0
    threading.Thread(target=watch, daemon=True).start()
    timer = threading.Timer(LOGIN_TIMEOUT, cancel_login, (proc, "登入逾時，請再試一次"))
    timer.daemon = True
    timer.start()


def cancel_login(proc=None, reason="已取消登入"):
    p = _login["proc"]
    if p is None or p.poll() is not None or (proc is not None and proc is not p):
        return
    _login["error"] = reason
    if os.name == "nt":                 # npm 版的 codex 是 .cmd，要連底下的行程一起結束
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    else:
        p.kill()


# ---------- 狀態 ----------
def problem():
    """目前的設定不能用的原因；可以用就回傳空字串"""
    if not find_codex():
        return "尚未安裝 Codex"
    if mode() == "api":
        return "" if key_info()[0] else "尚未設定 key"
    return "" if login_status() == "chatgpt" else "尚未登入"


def status(force=False):
    """給設定面板用。不包含 key 與任何登入憑證"""
    key, source = key_info()
    out = {"mode": mode(), "installed": bool(find_codex()), "source": source, "models": [],
           "login": login_status(force), "logging_in": logging_in(),
           "login_url": _login["url"] if logging_in() else "", "login_error": _login["error"]}
    out["problem"] = problem()
    if out["mode"] == "api" and key:
        try:
            out["models"] = list_models(key)
        except CodexError as e:
            out["error"] = str(e)
    return out


def ask_json(cmd, messages, match, env=None, timeout=15):
    """啟動一個用 JSON 行溝通的程式，送出 messages，回傳第一個符合 match 的回應；失敗或逾時回傳 None"""
    try:
        proc = subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=NO_WINDOW, start_new_session=os.name != "nt")
    except OSError:
        return None

    def kill():
        if os.name == "nt":             # .cmd / .bat 底下的行程要一起結束
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        else:
            proc.kill()
    timer = threading.Timer(timeout, kill)
    timer.start()
    try:
        for m in messages:
            proc.stdin.write(json.dumps(m).encode("utf-8") + b"\n")
        proc.stdin.flush()
        for line in iter(proc.stdout.readline, b""):
            try:
                d = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(d, dict) and match(d):
                return d
    except OSError:
        pass
    finally:
        timer.cancel()
        if proc.poll() is None:
            kill()
        for f in (proc.stdin, proc.stdout):
            try:
                f.close()
            except OSError:
                pass
        proc.wait()
    return None


def _app_server(method, env, **extra):
    """向 codex app-server 送一個查詢 (不會呼叫模型)，回傳整個回應；失敗或逾時回傳 None"""
    return ask_json([find_codex(), "app-server"], [
        {"id": 0, "method": "initialize", "params": {"clientInfo": {"name": "claude_gui", "version": "1"}}},
        {"method": "initialized"}, dict({"id": 1, "method": method}, **extra)], lambda d: d.get("id") == 1, env)


def catalog():
    """Codex 提供的模型清單 (名稱與說明)，不會呼叫模型：[{value, name, description, default}]"""
    if problem():
        return []
    env = _clean_env()
    if mode() == "api":
        env["CODEX_API_KEY"] = key_info()[0]
    res = _app_server("model/list", env, params={})
    items = ((res or {}).get("result") or {}).get("data")
    return [{"value": m["id"], "name": str(m.get("displayName") or m["id"]), "description": str(m.get("description") or ""),
             "default": bool(m.get("isDefault"))}
            for m in (items if isinstance(items, list) else [])
            if isinstance(m, dict) and MODEL_NAME.match(str(m.get("id") or "")) and not m.get("hidden")]


# ---------- 訂閱額度 ----------
def _window_label(mins):
    if mins == 300:
        return "目前工作階段 (5 小時)"
    if mins == 10080:
        return "本週"
    if not isinstance(mins, (int, float)) or mins <= 0:
        return "額度"
    return "%g 天" % round(mins / 1440, 1) if mins >= 1440 else "%g 小時" % round(mins / 60, 1)


def _limits(result):
    """account/rateLimits/read 的結果 → 跟 Claude 用量一樣的格式"""
    main, by_id = result.get("rateLimits"), result.get("rateLimitsByLimitId")
    main = main if isinstance(main, dict) else {}
    others = [v for k, v in (by_id if isinstance(by_id, dict) else {}).items()
              if isinstance(v, dict) and k != main.get("limitId") and v != main]
    out = []
    for snap in [main] + others:
        name = "" if snap is main else str(snap.get("limitName") or snap.get("limitId") or "其他") + " · "
        for win in (snap.get("primary"), snap.get("secondary")):
            if not isinstance(win, dict) or not isinstance(win.get("usedPercent"), (int, float)):
                continue
            try:                        # resetsAt 是 Unix 秒數，可能沒有
                resets = time.strftime("%m/%d %H:%M", time.localtime(win["resetsAt"])) if win.get("resetsAt") else ""
            except (TypeError, ValueError, OverflowError, OSError):
                resets = ""
            out.append({"label": name + _window_label(win.get("windowDurationMins")), "percent": win["usedPercent"],
                        "resets": resets, "detail": ""})
    return out


def usage(force=False):
    """ChatGPT 訂閱的額度 (不會呼叫模型)。API key 是按用量計費，沒有額度百分比"""
    with USAGE_LOCK:
        why = problem()
        if why:
            return {"error": "ChatGPT " + why}
        if mode() == "api":
            return {"limits": [], "text": "", "note": "目前用 API key 計費，沒有訂閱額度；費用請到 OpenAI 後台查看"}
        if not force and _usage["data"] and time.time() - _usage["at"] < USAGE_TTL:
            return _usage["data"]
        res = _app_server("account/rateLimits/read", _clean_env())
        if not res:
            return {"error": "Codex 沒有回應，請稍後再試"}
        result = res.get("result")
        if not isinstance(result, dict):
            err = res.get("error")
            return {"error": str((err.get("message") if isinstance(err, dict) else err) or "查詢失敗")[:500]}
        shown = {k: result[k] for k in ("rateLimits", "rateLimitsByLimitId") if k in result}   # 不把 accountId 送到網頁
        data = {"limits": _limits(result), "text": json.dumps(shown, ensure_ascii=False, indent=2),
                "fetched": int(time.time() * 1000)}
        _usage.update(at=time.time(), data=data)
        return data


# ---------- 執行 ----------
def _toml(s):
    return "'%s'" % s if "'" not in s else json.dumps(s, ensure_ascii=False)


def command(cwd, permission, model="", session="", images=(), mcp=None, isolated=False):
    """回傳 (指令, 環境變數)。prompt 由 stdin 送入。mcp：{名稱: [執行檔, 參數...]}。
    isolated：不載入使用者自己的設定 (其他 MCP、hooks、規則)，也不留下對話紀錄；登入不受影響"""
    why = problem()
    if why:
        raise CodexError("ChatGPT 還不能使用：%s。請到右上角 MCP 的 🤖 ChatGPT 設定" % why)
    env = _clean_env()
    if mode() == "api":
        env["CODEX_API_KEY"] = key_info()[0]
    cmd = [find_codex(), "exec", "--json", "--skip-git-repo-check",
           "-c", "approval_policy='never'",      # 非互動執行，沒有人可以按同意
           "-c", "shell_environment_policy.exclude=['CODEX_API_KEY','OPENAI_API_KEY']",   # 模型執行的指令看不到 key
           "-s", SANDBOX.get(permission, "read-only"), "-C", cwd]
    if os.name == "nt":                   # 沒開沙箱時，Codex 在 Windows 會連讀檔指令都擋掉
        cmd += ["-c", "windows.sandbox='unelevated'"]
    if os.environ.get("OPENAI_BASE_URL"):
        cmd += ["-c", "openai_base_url='%s'" % API]
    if isolated:
        cmd += ["--ignore-user-config", "--ignore-rules", "--ephemeral"]
    for name, run in (mcp or {}).items():
        key = "mcp_servers.%s." % name
        for k, v in (("command", _toml(run[0])), ("args", "[%s]" % ",".join(map(_toml, run[1:]))),
                     ("env_vars", "[%s]" % ",".join(map(_toml, MCP_ENV))), ("tool_timeout_sec", "420")):
            cmd += ["-c", key + k + "=" + v]
    if model:
        cmd += ["-m", model]
    if isinstance(session, str) and re.fullmatch(re.escape(SESSION) + r"[0-9a-fA-F\-]{8,64}", session):
        cmd += ["resume", session[len(SESSION):]]
    return cmd + ["--image=" + p for p in images] + ["-"], env


def generated_images(session):
    """Codex 內建生圖工具在這個 session 存下的圖片 (依時間排序)。--json 事件不含圖片內容，只能從它的資料夾拿"""
    if not (isinstance(session, str) and re.fullmatch(re.escape(SESSION) + r"[0-9a-fA-F\-]{8,64}", session)):
        return []
    home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    folder = os.path.join(home, "generated_images", session[len(SESSION):])
    try:
        found = [e for e in os.scandir(folder) if e.is_file() and os.path.splitext(e.name)[1].lower() in (".png", ".jpg", ".jpeg", ".webp")]
        return [e.path for e in sorted(found, key=lambda e: e.stat().st_mtime)]
    except OSError:
        return []


class Translator:
    """codex exec --json 的事件 → 跟 claude stream-json 一樣的事件，前端用同一套程式顯示"""

    def __init__(self, resumed):
        self.resumed, self.thread = resumed, ""
        self.t0, self.started = time.time(), set()
        self.error, self.done = "", False

    @staticmethod
    def _tool(it):
        kind = it.get("type")
        if kind == "command_execution":
            return "Shell", {"command": it.get("command") or ""}
        if kind == "file_change":
            files = [c for c in it.get("changes") or [] if isinstance(c, dict)]
            return "Edit", {"file_path": ", ".join(str(c.get("path")) for c in files), "changes": files}
        if kind == "mcp_tool_call":
            return "mcp__%s__%s" % (it.get("server"), it.get("tool")), it.get("arguments") or {}
        if kind == "web_search":
            return "WebSearch", {"query": it.get("query") or ""}
        if kind == "tool_call":           # 沒有細節的工具呼叫，例如被沙箱擋下的指令
            return str(it.get("tool") or "tool"), {}
        return None

    def _usage(self, u):
        """codex 回報的是整段對話的累計，換算成這一輪的用量；不知道之前的累計就不顯示"""
        now = [u.get(k) or 0 for k in ("input_tokens", "cached_input_tokens", "output_tokens")]
        old = _totals.get(self.thread) or (None if self.resumed else [0, 0, 0])
        _totals[self.thread] = now
        if old is None or any(n < o for n, o in zip(now, old)):
            return None
        inp, cached, out = (n - o for n, o in zip(now, old))
        return {"input_tokens": max(inp - cached, 0), "cache_read_input_tokens": cached, "output_tokens": out}

    def feed(self, ev):
        """一個 codex 事件 → [送給前端的事件]"""
        kind, it = ev.get("type"), ev.get("item") or {}
        wrap = lambda d: {"type": "claude", "data": d}
        if kind == "thread.started":
            self.thread = str(ev.get("thread_id") or "")
            return [wrap({"type": "system", "subtype": "init", "session_id": SESSION + self.thread})]
        if kind == "error":             # 重新連線時也會送，不一定是失敗；真的失敗時才顯示
            self.error = str(ev.get("message") or "")
        elif kind == "turn.failed":
            self.error = str((ev.get("error") or {}).get("message") or self.error)
        elif kind == "turn.completed":
            self.done = True
            return [wrap({"type": "result", "subtype": "success", "usage": self._usage(ev.get("usage") or {}),
                          "duration_ms": int((time.time() - self.t0) * 1000)})]
        elif kind in ("item.started", "item.completed"):
            iid, end = str(it.get("id")), kind == "item.completed"
            if it.get("type") == "agent_message" and end:
                return [wrap({"type": "assistant", "message": {
                    "id": iid, "content": [{"type": "text", "text": str(it.get("text") or "")}]}})]
            if it.get("type") == "error" and end and it.get("severity") != "warning":
                return [{"type": "stderr", "text": str(it.get("message") or "")}]
            tool, out = self._tool(it), []
            if tool and iid not in self.started:
                self.started.add(iid)
                out.append(wrap({"type": "assistant", "message": {"id": iid, "content": [
                    {"type": "tool_use", "id": iid, "name": tool[0], "input": tool[1]}]}}))
            if tool and end:
                err = it.get("error")
                text = it.get("aggregated_output") or (err.get("message") if isinstance(err, dict) else err) or ""
                res, bad = it.get("result"), False
                if isinstance(res, dict) and isinstance(res.get("content"), list):   # MCP 工具：只取文字
                    text = text or "\n".join(str(c.get("text") or "") for c in res["content"] if isinstance(c, dict))
                    bad = bool(res.get("isError") or res.get("is_error"))
                elif not text and res is not None:
                    text = json.dumps(res, ensure_ascii=False)
                out.append(wrap({"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": iid, "content": str(text),
                     "is_error": it.get("status") in ("failed", "declined") or bool(it.get("exit_code")) or bad}]}}))
            return out
        return []


def explain(text):
    low = text.lower()
    if "usage limit" in low or "quota" in low or "rate limit" in low or "429" in low:
        head = ("ChatGPT 訂閱額度已用完，請等額度重置；要改用 API 計費請到右上角 MCP 的 🤖 ChatGPT 切換" if mode() == "subscription"
                else "OpenAI API 額度已用完或請求太頻繁，請檢查帳單或稍後再試")
    elif "401" in low or "unauthorized" in low or "not logged in" in low or "api key" in low:
        head = "ChatGPT 授權無效，請到右上角 MCP 的 🤖 ChatGPT 重新設定"
        _status["at"] = 0
    else:
        head = "ChatGPT 執行失敗"
    return "%s\n%s" % (head, text.strip()[:1500])
