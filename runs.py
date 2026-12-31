"""背景執行的事件紀錄。

任務在伺服器背景執行，事件依序寫進 history/runs/<run_id>.jsonl；網頁 (電腦或手機) 只是讀取者，
斷線、鎖定螢幕、重新整理都不影響任務，重新連上時用最後收到的序號補回。

檔案格式：第一行 {"head": {"chat": 對話 id, "compact": bool}}，之後每行 {"seq": n, "ev": 事件}，最後一個事件是 run_end。
沒有 run_end 又不在執行中 = 伺服器中途結束 (interrupted)。
"""
import json
import os
import re
import threading
import time

RUN_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
MAX_BYTES = 50 * 1024 * 1024      # 單一紀錄的上限；超過後不再保留大型輸出
KEEP_BYTES = 4096                 # 超過上限後，這麼小的事件仍完整保留


class Bus:
    """有任何對話或執行狀態改變時通知所有網頁重新讀取清單"""

    def __init__(self):
        self.cond = threading.Condition()
        self.version = 0

    def touch(self):
        with self.cond:
            self.version += 1
            self.cond.notify_all()

    def wait(self, seen, timeout):
        with self.cond:
            if self.version == seen:
                self.cond.wait(timeout)
            return self.version


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def text_delta(ev):
    """這個事件如果只是一小段文字，回傳 (來源, 文字)；來源相同的相鄰片段可以合併"""
    d = ev.get("data") if ev.get("type") == "claude" else None
    e = d.get("event") if isinstance(d, dict) and d.get("type") == "stream_event" else None
    delta = e.get("delta") if isinstance(e, dict) and e.get("type") == "content_block_delta" else None
    if isinstance(delta, dict) and delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
        return (ev.get("agent"), d.get("parent_tool_use_id"), e.get("index")), delta["text"]
    return None


def shorten(ev):
    """紀錄已達上限：拿掉大型工具結果與程式輸出，保留事件本身 (工具狀態仍然正確)。回傳 None = 不記錄"""
    if ev.get("type") == "output":
        return None
    d = ev.get("data") if ev.get("type") == "claude" else None
    content = (d.get("message") or {}).get("content") if isinstance(d, dict) and d.get("type") == "user" else None
    if isinstance(content, list) and len(encode(ev)) > KEEP_BYTES:
        content = [dict(b, content="(紀錄已達上限，內容未保留)") if isinstance(b, dict) and b.get("type") == "tool_result" else b
                   for b in content]
        keep = {k: d[k] for k in ("type", "session_id", "parent_tool_use_id") if k in d}
        return dict(ev, data=dict(keep, message={"content": content}))
    return ev


class RunLog:
    """執行中的紀錄：同時放在記憶體 (給即時讀取) 與檔案 (給之後讀取)"""

    def __init__(self, path, chat):
        self.path, self.chat = path, chat
        self.cond = threading.Condition()
        self.lines = []            # 第 n 個 = 序號 n+1
        self.size = 0
        self.full = self.ended = False
        self.error = None          # 寫檔失敗的原因；紀錄留在記憶體，任務照常執行
        self.file = None
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            self.file = open(path, "wb")
            self.file.write(encode({"head": {"chat": chat, "compact": False}}) + b"\n")
            self.file.flush()
        except OSError as e:
            self._broken(e)

    def _broken(self, e):
        first, self.error = self.error is None, str(e)
        if self.file:
            try:
                self.file.close()
            except OSError:
                pass
            self.file = None
        if first:
            self._add({"type": "stderr", "text": "無法寫入執行紀錄 (%s)。任務會繼續，但伺服器重新啟動後看不到完整過程" % e})

    def _add(self, ev):
        line = encode({"seq": len(self.lines) + 1, "ev": ev})
        self.lines.append(line)
        self.size += len(line)
        if self.file:
            try:
                self.file.write(line + b"\n")
                self.file.flush()
            except OSError as e:
                self._broken(e)

    def append(self, ev):
        with self.cond:
            if self.ended:
                return
            if self.size > MAX_BYTES:
                if not self.full:
                    self.full = True
                    self._add({"type": "stderr", "text": "執行紀錄超過 %dMB，之後的大型輸出不再保留" % (MAX_BYTES // 1024 // 1024)})
                ev = shorten(ev)
            if ev is not None:
                self._add(ev)
            self.cond.notify_all()

    def finish(self, ev):
        """寫入最後一個事件並壓縮檔案。回傳檔案是否完整 (不完整時呼叫者要保留這個物件)"""
        with self.cond:
            if self.ended:
                return self.error is None
            self._add(dict(ev, type="run_end"))
            self.ended = True
            if self.file:
                try:
                    self.file.close()
                except OSError as e:
                    self.error = str(e)
                self.file = None
            self.cond.notify_all()
        if self.error is None:
            self._compact()
        return self.error is None

    def _compact(self):
        """把逐字送出的文字合併成一段，之後開啟對話會快很多。失敗就保留原檔 (內容一樣，只是比較大)"""
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "wb") as f:
                f.write(encode({"head": {"chat": self.chat, "compact": True}}) + b"\n")
                held = None        # [序號, 事件, 來源, [文字…]]

                def flush():
                    if held:
                        held[1]["data"]["event"]["delta"]["text"] = "".join(held[3])
                        f.write(encode({"seq": held[0], "ev": held[1]}) + b"\n")
                for line in self.lines:
                    if b'"text_delta"' not in line:
                        flush()
                        held = None
                        f.write(line + b"\n")
                        continue
                    row = json.loads(line.decode("utf-8"))
                    part = text_delta(row["ev"])
                    if part and held and held[2] == part[0]:
                        held[0] = row["seq"]
                        held[3].append(part[1])
                        continue
                    flush()
                    held = [row["seq"], row["ev"], part[0], [part[1]]] if part else None
                    if not part:
                        f.write(line + b"\n")
                flush()
            os.replace(tmp, self.path)
        except (OSError, ValueError):
            try:
                os.remove(tmp)
            except OSError:
                pass

    def follow(self, after, tick=1.0):
        """從序號 after 之後開始，每次給一批 (bytes 清單)；沒有新內容時每 tick 秒給一次空清單"""
        pos = max(0, after)
        while True:
            with self.cond:
                if pos >= len(self.lines) and not self.ended:
                    self.cond.wait(tick)
                batch, ended = self.lines[pos:pos + 200], self.ended
                pos += len(batch)
                done = ended and pos >= len(self.lines)
            yield batch
            if done:
                return


def open_log(path):
    for i in range(20):        # Windows：壓縮後換檔的瞬間會打不開，稍等再試
        try:
            return open(path, "rb")
        except PermissionError:
            time.sleep(0.05)
    return open(path, "rb")


def read_head(path):
    try:
        with open_log(path) as f:
            head = json.loads(f.readline().decode("utf-8")).get("head")
            return head if isinstance(head, dict) else None
    except (OSError, ValueError, AttributeError):
        return None


def read_file(path, after):
    """已經結束的紀錄，逐批讀出 (bytes 清單)。壓縮過的檔案序號不連續，所以一律從頭給，並先送 reset"""
    head = read_head(path) or {}
    with open_log(path) as f:
        f.readline()
        if after and head.get("compact"):
            after = 0
            yield [encode({"reset": True})]
        batch, size, last, ended = [], 0, 0, False
        for line in f:
            try:
                row = json.loads(line.decode("utf-8"))
                last, ended = row["seq"], row["ev"].get("type") == "run_end"
            except (ValueError, KeyError, TypeError, AttributeError):
                continue           # 當機時可能只寫了半行
            if last <= after:
                continue
            batch.append(line.rstrip(b"\r\n"))
            size += len(line)
            if size > 65536:
                yield batch
                batch, size = [], 0
        if not ended:
            batch.append(encode({"seq": last + 1, "ev": {"type": "run_end", "state": "interrupted"}}))
        yield batch


class Fallback:
    """收集最後的回覆文字，存進對話檔當備援：執行紀錄遺失時仍看得到回覆"""
    LIMIT = 200000

    def __init__(self):
        self.agents = {}           # agent id (一般對話是 None) → {"name", "text", "result"}
        self.error = ""

    def feed(self, ev):
        if ev.get("type") == "route":
            for a in ev.get("agents") or []:
                self._of(a["id"])["name"] = a.get("name") or a["id"]
        elif ev.get("type") == "stderr":
            self.error = str(ev.get("text") or "")
        elif ev.get("type") == "output":
            self._text(None, str(ev.get("text") or ""))
        elif ev.get("type") == "claude":
            d, part = ev.get("data") or {}, text_delta(ev)
            if part and not part[0][1]:
                self._text(ev.get("agent"), part[1])
            elif d.get("type") == "result" and isinstance(d.get("result"), str):
                self._of(ev.get("agent"))["result"] = d["result"]

    def _of(self, aid):
        return self.agents.setdefault(aid, {"name": "", "text": [], "size": 0, "result": ""})

    def _text(self, aid, text):
        a = self._of(aid)
        if a["size"] < self.LIMIT:
            a["text"].append(text)
            a["size"] += len(text)

    def text(self):
        out = [(a["name"], (a["result"] or "".join(a["text"]))[:self.LIMIT]) for a in self.agents.values()]
        out = [(n, t) for n, t in out if t.strip()]
        if len(out) > 1:
            return "\n\n".join("**%s**\n\n%s" % (n, t) for n, t in out)
        return out[0][1] if out else self.error


def now_ms():
    return int(time.time() * 1000)
