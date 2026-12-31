"""背景執行與同步的測試：任務不受斷線影響、紀錄可以補回、同一對話不會被兩邊寫壞。

  python tests/test_runs.py
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_gemini as base  # noqa: E402
import runs  # noqa: E402
import server  # noqa: E402


def delta(text, **kw):
    return dict({"type": "claude", "data": {"type": "stream_event", "event": {
        "type": "content_block_delta", "delta": {"type": "text_delta", "text": text}}}}, **kw)


def request(method, path, body=None, timeout=20):
    req = urllib.request.Request(base.GUI + path, method=method, data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def stream(path, timeout=20):
    """逐一取得 SSE 的資料"""
    with urllib.request.urlopen(base.GUI + path, timeout=timeout) as r:
        for line in r:
            if line.startswith(b"data: "):
                yield json.loads(line[6:].decode("utf-8"))


class RunsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.gate, self.calls = threading.Event(), []
        self.addCleanup(self.gate.set)

        def fake(emit, group, cmd, *args):   # 代替 claude：送一段文字，等測試放行，再送完
            self.calls.append(cmd)
            emit({"type": "claude", "data": {"type": "system", "session_id": "abcdef12-0001"}})
            for c in "半段":
                emit(delta(c))
            while not self.gate.wait(0.02):
                if group.stopped:
                    return -1
            for c in "完成了":
                emit(delta(c))
            emit({"type": "claude", "data": {"type": "result", "subtype": "success", "session_id": "abcdef12-0001"}})
            return 0
        for p in (patch.object(server, "HISTORY", tmp.name), patch.object(server, "CLAUDE", "fake"),
                  patch.object(server.Handler, "_claude_run", staticmethod(fake))):
            p.start()
            self.addCleanup(p.stop)

    def start(self, rid="run1", cid="chat1", revision=None, text="hi", **kw):
        return request("POST", "/api/runs", dict({
            "run_id": rid, "chat_id": cid, "revision": revision, "chat": {"title": "標題", "cwd": self.dir},
            "user": {"text": text}, "mode": "claude", "message": text, "cwd": self.dir}, **kw))

    def chat(self, cid="chat1"):
        return request("GET", "/api/chats/" + cid)[1]

    def wait(self, rid="run1", cid="chat1"):
        for _ in range(500):
            if cid not in server.CHAT_RUNS and rid not in server.JOBS:
                return
            time.sleep(0.02)
        self.fail("任務沒有結束")

    @staticmethod
    def text(items):
        return "".join(p[1] for p in (runs.text_delta(i["ev"]) for i in items if "ev" in i) if p)

    def test_survives_disconnect_and_resumes(self):
        code, res = self.start()
        self.assertEqual((code, res["revision"]), (202, 1))
        got = []
        for ev in stream("/api/runs/run1/events"):   # 看到一半就斷線 (手機鎖定螢幕)
            got.append(ev)
            if self.text(got) == "半段":
                break
        last = max(e["seq"] for e in got if "seq" in e)
        self.assertEqual(server.CHAT_RUNS, {"chat1": "run1"})
        self.assertEqual(request("GET", "/api/chats")[1]["chats"][0]["running"], "run1")
        self.assertEqual(self.chat()["sessionId"], "abcdef12-0001")    # 還沒結束就已經存下來
        threading.Timer(0.5, self.gate.set).start()
        rest = list(stream("/api/runs/run1/events?after=%d" % last))   # 重新連上：只補後面的，不重複
        seqs = [e["seq"] for e in rest if "seq" in e]
        self.assertEqual(seqs, list(range(last + 1, last + 1 + len(seqs))))
        self.assertEqual(self.text(rest), "完成了")
        self.assertEqual(rest[-1]["ev"]["state"], "done")
        self.wait()
        chat = self.chat()
        self.assertEqual([m["role"] for m in chat["messages"]], ["user", "assistant"])
        self.assertEqual((chat["title"], chat["messages"][1]["state"], chat["messages"][1]["parts"]),
                         ("標題", "done", [{"kind": "text", "text": "半段完成了"}]))
        self.assertEqual(rest[-1]["ev"]["revision"], chat["revision"])

    def test_compacted_log_replays_from_start(self):
        self.gate.set()
        self.start()
        self.wait()
        full = list(stream("/api/runs/run1/events"))
        self.assertEqual(self.text(full), "半段完成了")
        self.assertEqual(sum(runs.text_delta(e["ev"]) is not None for e in full), 1)
        again = list(stream("/api/runs/run1/events?after=3"))
        self.assertEqual(again[0], {"reset": True})
        self.assertEqual(again[1:], full)

    def test_same_run_id_runs_once(self):
        self.gate.set()
        self.assertEqual(self.start()[0], 202)
        self.assertEqual(self.start()[0], 202)
        self.wait()
        self.assertEqual(self.start()[0], 202)
        self.assertEqual(self.start(cid="other")[0], 409)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.chat()["messages"]), 2)

    def test_one_run_per_chat_and_conflicts(self):
        self.start()
        self.assertEqual(self.start("run2", revision=1)[0], 409)
        self.assertEqual(request("DELETE", "/api/chats/chat1?revision=1")[0], 409)
        self.assertEqual(request("PUT", "/api/chats/chat1", {"messages": [], "revision": 1})[0], 409)
        self.assertEqual(self.start("run3", "chat2")[0], 202)   # 其他對話可以同時執行
        self.gate.set()
        self.wait()
        self.wait("run3", "chat2")
        code, res = self.start("run4", revision=1)              # 用舊的版本送出
        self.assertEqual((code, res["conflict"]), (409, True))
        self.wait("run4")
        self.assertFalse(os.path.exists(server.run_path("run4")))
        self.assertEqual(len(self.chat()["messages"]), 2)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.start("run4", revision=self.chat()["revision"])[0], 202)
        self.wait("run4")
        self.assertEqual(len(self.chat()["messages"]), 4)

    def test_meta_change_while_running(self):
        self.start()
        self.assertEqual(request("POST", "/api/chats/chat1/meta", {"title": "新名稱", "revision": 1})[0], 200)
        self.gate.set()
        self.wait()
        self.assertEqual((self.chat()["title"], len(self.chat()["messages"])), ("新名稱", 2))

    def test_stop_and_timeout(self):
        self.start()
        self.assertTrue(request("POST", "/api/stop", {"run_id": "run1"})[1]["ok"])
        self.wait()
        self.assertEqual(list(stream("/api/runs/run1/events"))[-1]["ev"]["state"], "stopped")
        with patch.object(server, "MAX_RUN_SECONDS", 0.2):
            self.start("run2", "chat2")
            self.wait("run2", "chat2")
        self.assertEqual(self.chat("chat2")["messages"][1]["state"], "timeout")

    def test_validation_leaves_nothing(self):
        for kw in ({"text": ""}, {"cwd": os.path.join(self.dir, "none")}, {"mode": "assistant"},
                   {"rid": "../x"}, {"cid": "../x"}, {"chat": None}):
            self.assertEqual(self.start(**kw)[0], 400, kw)
        self.wait()
        self.assertEqual((os.listdir(self.dir), server.CHAT_RUNS, server.JOBS), ([], {}, {}))

    def test_interrupted_and_torn_line(self):
        self.gate.set()
        self.start()
        self.wait()
        path = server.run_path("run1")
        with open(path, "rb") as f:
            lines = f.readlines()
        with open(path, "wb") as f:
            f.writelines(lines[:-1] + [lines[-1][:10]])
        out = list(stream("/api/runs/run1/events"))
        self.assertEqual(out[-1]["ev"], {"type": "run_end", "state": "interrupted"})
        self.assertEqual(self.text(out), "半段完成了")

    def test_disk_failure_keeps_running(self):
        with patch.object(runs, "open", create=True, side_effect=OSError("磁碟已滿")):
            self.start()
            self.gate.set()
            out = list(stream("/api/runs/run1/events"))
        self.assertIn("磁碟已滿", json.dumps(out, ensure_ascii=False))
        self.assertEqual((self.text(out), out[-1]["ev"]["state"]), ("半段完成了", "done"))
        self.assertEqual(self.chat()["messages"][1]["parts"][0]["text"], "半段完成了")
        self.assertEqual(self.text(list(stream("/api/runs/run1/events"))), "半段完成了")   # 結束後仍看得到
        server.JOBS.pop("run1")

    def test_delete_removes_only_own_logs(self):
        self.gate.set()
        self.start()
        self.start("run2", "chat2")
        self.wait()
        self.wait("run2", "chat2")
        path = os.path.join(self.dir, "chat1.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        data["messages"].append({"role": "assistant", "run_id": "run2"})
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        self.assertEqual(request("DELETE", "/api/chats/chat1?revision=%d" % data["revision"])[0], 200)
        self.assertFalse(os.path.exists(server.run_path("run1")))
        self.assertTrue(os.path.exists(server.run_path("run2")))

    def test_change_notifications(self):
        seen = []

        def listen():
            try:
                for e in stream("/api/events", 4):
                    seen.append(e)
            except OSError:
                pass
        threading.Thread(target=listen, daemon=True).start()
        time.sleep(0.5)
        self.assertEqual(seen, [{"type": "changed"}])   # 連上一定先送一次
        self.gate.set()
        self.start()
        self.wait()
        time.sleep(1)
        self.assertGreater(len(seen), 1)

    def test_size_limit(self):
        log = runs.RunLog(os.path.join(self.dir, "runs", "big.jsonl"), "c")
        big = {"type": "claude", "data": {"type": "user", "tool_use_result": "x" * 9000, "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t", "content": "x" * 9000}]}}}
        with patch.object(runs, "MAX_BYTES", 20000):
            for _ in range(10):
                log.append(big)
                log.append({"type": "output", "text": "y" * 100})
            log.append(delta("結尾"))
        self.assertTrue(log.finish({"state": "done"}))
        self.assertLess(os.path.getsize(log.path), 45000)
        rows = [json.loads(x) for b in runs.read_file(log.path, 0) for x in b]
        kept = [r["ev"] for r in rows if r["ev"].get("data", {}).get("type") == "user"]
        self.assertEqual(len(kept), 10)
        self.assertIn("未保留", kept[-1]["data"]["message"]["content"][0]["content"])
        self.assertEqual(self.text(rows), "結尾")

    def test_compact_keeps_agents_apart(self):
        log = runs.RunLog(os.path.join(self.dir, "runs", "g.jsonl"), "c")
        for t, a in (("a", "x"), ("b", "x"), ("1", "y"), ("c", "x")):
            log.append(delta(t, agent=a))
        log.finish({"state": "done"})
        rows = [json.loads(x)["ev"] for b in runs.read_file(log.path, 0) for x in b][:-1]
        self.assertEqual([(r["agent"], runs.text_delta(r)[1]) for r in rows], [("x", "ab"), ("y", "1"), ("x", "c")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
