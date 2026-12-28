"""Claude 以外的模型 (目前只有 Gemini)：API key 管理、模型清單、串流聊天。只用 Python 標準函式庫。

走 Gemini 的 OpenAI 相容端點，之後要加其他供應商時可以共用同一套請求格式。
API key：環境變數 GEMINI_API_KEY / GOOGLE_API_KEY 優先，其次是專案根目錄的 gemini_key.txt (與 tools/gemini.py 共用)。
"""
import base64
import json
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.path.join(BASE, "gemini_key.txt")
# GEMINI_BASE_URL 只給測試用 (指向本機的模擬伺服器)
API = (os.environ.get("GEMINI_BASE_URL") or "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
PREFIX = "gemini:"                       # 前端送來的 model 格式：gemini:<模型名稱>
MODEL_NAME = re.compile(r"^[\w.\-]{1,100}$")
# API 不會說哪些模型免費；免費額度主要在 Flash 系列，所以只列 Flash，並排除不能拿來聊天的，
# 以及免費額度為 0 的 omni、新帳號已不能使用的 1.x / 2.x
NOT_CHAT = re.compile(r"image|tts|live|audio|embed|transcri|translat|robotic|computer|dialog|omni|gemini-[12]\.", re.I)
IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
              ".webp": "image/webp", ".bmp": "image/bmp"}
MAX_CHARS = 200000     # 一次請求最多送出的文字量 (超過就捨棄較舊的對話)，避免一則訊息用光免費額度
MAX_IMAGES = 8
MODELS_TTL = 600
TIMEOUT_TEXT = "Gemini 太久沒有回應，可能正在忙碌，請稍後再試或換一個模型"
_models = {"key": None, "at": 0, "data": None}


class ProviderError(Exception):
    pass


# ---------- API key ----------
def key_info():
    """回傳 (key, 來源)；來源是 env / file / ''"""
    key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if key:
        return key, "env"
    try:
        with open(KEY_FILE, encoding="utf-8-sig") as f:
            key = f.read().strip()
    except OSError:
        key = ""
    return (key, "file") if key else ("", "")


def save_key(key):
    """先向 Google 驗證，成功才存檔；空字串 = 移除"""
    key = key.strip()
    if key_info()[1] == "env":
        raise ProviderError("目前使用環境變數裡的 API key，請改環境變數後重新啟動伺服器")
    if not key:
        try:
            os.remove(KEY_FILE)
        except FileNotFoundError:
            pass
        return
    if not re.fullmatch(r"[\x21-\x7e]{10,300}", key):
        raise ProviderError("API key 格式不正確，請確認有完整複製")
    list_models(key)
    fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(key + "\n")


# ---------- HTTP ----------
def _error_text(raw):
    try:
        obj = json.loads(raw)
        if isinstance(obj, list):       # 相容端點的錯誤有時包在陣列裡
            obj = obj[0]
        err = obj["error"]
        return str(err.get("message") if isinstance(err, dict) else err)
    except (ValueError, KeyError, IndexError, TypeError):
        return raw.strip()


def _explain(code, detail):
    low = detail.lower()
    if code in (401, 403) or "api key" in low:
        head = "Gemini API key 無效或沒有權限，請到右上角 MCP 的 🔑 Gemini 重新設定"
    elif code == 429:
        head = ("這個模型在免費方案沒有額度，請改選其他 Flash 模型" if "limit: 0" in low
                else "Gemini 額度已用完或請求太頻繁，請稍後再試或換一個模型")
    elif code == 404:
        head = "找不到這個 Gemini 模型，請重新選擇"
    elif code >= 500:
        head = "Gemini 伺服器忙碌或暫時無法使用，請稍後再試"
    else:
        head = "Gemini API 錯誤"
    return "%s (HTTP %s)\n%s" % (head, code, detail[:1000])


def _open(path, key, body=None, timeout=120):
    req = urllib.request.Request(API + path, data=None if body is None else json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise ProviderError(_explain(e.code, _error_text(e.read().decode("utf-8", "replace"))))
    except OSError as e:                # URLError、逾時
        if isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError):
            raise ProviderError(TIMEOUT_TEXT)
        raise ProviderError("無法連線到 Gemini：%s" % (getattr(e, "reason", None) or e))


# ---------- 模型清單 ----------
def _model_order(name):
    ver = re.search(r"(\d+(?:\.\d+)?)", name)
    return ("latest" not in name, "preview" in name or "exp" in name, -float(ver.group(1)) if ver else 0, name)


def list_models(key=None):
    key = key or key_info()[0]
    if not key:
        return []
    if _models["key"] == key and time.time() - _models["at"] < MODELS_TTL:
        return _models["data"]
    try:
        with _open("/models", key, timeout=30) as r:
            items = json.loads(r.read().decode("utf-8")).get("data") or []
    except (ValueError, AttributeError, OSError) as e:
        raise ProviderError("讀取 Gemini 模型清單失敗：%s" % e)
    names = {str(m.get("id") or "").split("/")[-1] for m in items if isinstance(m, dict)}
    data = sorted((n for n in names if "flash" in n and MODEL_NAME.match(n) and not NOT_CHAT.search(n)),
                  key=_model_order)
    _models.update(key=key, at=time.time(), data=data)
    return data


# ---------- 訊息組合 ----------
def _file_text(path):
    """讀取文字檔 (Word 檔用上傳時轉好的 .txt)；不是文字就回傳 None"""
    src = path + ".txt" if os.path.isfile(path + ".txt") else path
    with open(src, "rb") as f:
        raw = f.read(MAX_CHARS * 4)
    if b"\0" in raw or raw.startswith(b"%PDF"):
        return None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("mbcs" if os.name == "nt" else "latin-1", "replace")


def _content(text, paths, room, images_left, strict):
    """一則訊息 → (content, 用掉的字數, 用掉的圖片數)。strict：目前這則訊息，讀不了的附件要報錯"""
    images, used = [], len(text)
    for p in paths:
        name = os.path.basename(p)
        mime = IMAGE_MIME.get(os.path.splitext(p)[1].lower())
        if mime:
            if len(images) >= images_left:
                if strict:
                    raise ProviderError("一次最多只能附 %d 張圖片給 Gemini" % MAX_IMAGES)
                text += "\n[圖片 %s 已省略]" % name
                continue
            with open(p, "rb") as f:
                images.append({"type": "image_url", "image_url": {
                    "url": "data:%s;base64,%s" % (mime, base64.b64encode(f.read()).decode())}})
            continue
        body = _file_text(p)
        if body is None:
            if strict:
                raise ProviderError("Gemini 聊天目前只支援圖片和文字類檔案，無法讀取：%s" % name)
            continue
        if used + len(body) > room:
            if strict:
                raise ProviderError("附件太大 (文字總量上限 %d 字)：%s" % (MAX_CHARS, name))
            text += "\n[檔案 %s 已省略]" % name
            continue
        text += "\n\n[附件 %s]\n%s\n[附件結束]" % (name, body)
        used += len(body)
    return ([{"type": "text", "text": text or "請看圖片"}] + images if images else text), used, len(images)


def build_messages(history, text, paths, system=""):
    """history: [{role, text, paths}] 由舊到新。從最新的往回放，直到超過上限"""
    if len(text) > MAX_CHARS:
        raise ProviderError("訊息太長 (上限 %d 字)" % MAX_CHARS)
    content, used, imgs = _content(text, paths, MAX_CHARS, MAX_IMAGES, True)
    out = [{"role": "user", "content": content}]
    for h in reversed(history):
        if used + len(h["text"]) > MAX_CHARS:
            break
        content, n, k = _content(h["text"], h["paths"], MAX_CHARS - used, MAX_IMAGES - imgs, False)
        if content:
            out.append({"role": h["role"], "content": content})
            used += n
            imgs += k
    out.reverse()
    while out[0]["role"] == "assistant":   # 對話要從使用者開始
        out.pop(0)
    return ([{"role": "system", "content": system}] if system else []) + out


# ---------- 串流 ----------
class ApiRun:
    """放進 server.py 的 RUNS，讓「停止」可以像對待子行程一樣結束它"""

    def __init__(self):
        self.stopped = threading.Event()
        self.finished = False

    def poll(self):
        return 0 if self.finished or self.stopped.is_set() else None

    def kill(self):
        self.stopped.set()

    def stream(self, model, messages):
        """產生 ("text", 文字)、("usage", dict)、("finish", 原因)。

        讀取放在另一條執行緒：就算 Google 還沒回應，按停止也能立刻結束。"""
        key = key_info()[0]
        if not key:
            raise ProviderError("還沒有設定 Gemini API key，請到右上角 MCP 的 🔑 Gemini 設定")
        q = queue.Queue()

        def reader():
            try:
                body = {"model": model, "messages": messages, "stream": True,
                        "stream_options": {"include_usage": True}}
                with _open("/chat/completions", key, body) as r:
                    for line in r:
                        if self.stopped.is_set():
                            return
                        line = line.decode("utf-8", "replace").strip()
                        if not line.startswith("data:"):
                            continue
                        line = line[5:].strip()
                        if line == "[DONE]":
                            break
                        obj = json.loads(line)
                        if isinstance(obj, dict) and obj.get("error"):
                            err = obj["error"]
                            code = err.get("code") if isinstance(err, dict) else None
                            raise ProviderError(_explain(code if isinstance(code, int) else 500, _error_text(line)))
                        if obj.get("usage"):
                            q.put(("usage", obj["usage"]))
                        for ch in obj.get("choices") or []:
                            text = (ch.get("delta") or {}).get("content")
                            if text:
                                q.put(("text", text))
                            if ch.get("finish_reason"):
                                q.put(("finish", ch["finish_reason"]))
                q.put(("end", None))
            except ProviderError as e:
                q.put(("error", str(e)))
            except TimeoutError:
                q.put(("error", TIMEOUT_TEXT))
            except Exception as e:      # 連線中斷、回應格式不對…
                q.put(("error", "Gemini 回應中斷：%s" % (e or e.__class__.__name__)))

        threading.Thread(target=reader, daemon=True).start()
        try:
            while not self.stopped.is_set():
                try:
                    kind, val = q.get(timeout=0.2)
                except queue.Empty:
                    continue
                if kind == "error":
                    raise ProviderError(val)
                if kind == "end":
                    return
                yield kind, val
        finally:
            self.finished = True


def claude_usage_format(u):
    """OpenAI 格式的用量 → 前端 tokenInfo() 使用的欄位"""
    prompt = u.get("prompt_tokens") or 0
    cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    # total 可能包含思考用的 token，completion_tokens 不一定有算進去
    out = max(u.get("completion_tokens") or 0, (u.get("total_tokens") or 0) - prompt)
    return {"input_tokens": max(prompt - cached, 0), "cache_read_input_tokens": cached, "output_tokens": out}
