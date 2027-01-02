"""圖形模式同時分派多個 agent 的測試：假的 claude + 模擬的 Gemini，不花額度。

  python tests/test_graph.py
"""
import json
import os
import sys
import threading
import time
import unittest

import test_gemini as base
from test_gemini import TMP, call, providers, server

FAKE = os.path.join(TMP.name, "fake_claude.py")
with open(FAKE, "w", encoding="utf-8") as f:
    f.write(r'''
import json, sys, time
if "--input-format" in sys.argv:      # 只查模型清單
    json.loads(sys.stdin.readline())
    m = lambda v, n, d, **k: dict(k, value=v, displayName=n, description=d)
    print(json.dumps({"type": "control_response", "response": {"subtype": "success", "response": {"models": [
        m("default", "Default", "Opus 9.1 \u00b7 Best"), m("opus", "Opus 9.1", "For complex work and everyday tasks"), m("sonnet", "Sonnet 9", "NEW-DESC"),
        m("bad model", "B", ""), m("claude-opus-8", "Opus 8", "Old", overflow=True)]}}}), flush=True)
    sys.exit()
text = sys.stdin.buffer.read().decode("utf-8")
def out(o): print(json.dumps(o), flush=True)
if "路由器" in text:
    msg = text.split("<<<")[-1]
    pick = lambda *ids: json.dumps({"agents": [{"agent": i, "task": "T-" + i} for i in ids], "reason": "R"})
    for key, res in (("PAIR", pick("gem", "cl", "gem", "none")), ("OLD", json.dumps({"agent": "cl", "task": "t"})),
                     ("QUOTA", pick("quota", "cl")), ("SLOW", pick("slow", "cl")), ("LIST", text), ("ECHO", json.dumps({"agent": "cl", "task": json.dumps(text)})), ("BAD", "??")):
        if key in msg:
            out({"result": res, "total_cost_usd": 0}); break
elif "建議使用者接下來最值得處理的一件事" in text:
    ok = sys.argv[sys.argv.index("--tools") + 1] == "" and all(x in sys.argv for x in ("--no-session-persistence", "--safe-mode", "--strict-mcp-config", "haiku"))
    out({"result": "NONE" if "THANKS" in text else "「幫我補上測試」\n多餘的說明", "is_error": "BROKEN" in text or not ok})
else:
    time.sleep(20 if "SLOW" in text else 1)
    if "IMAGE" in text:
        img = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD" * 100000}}
        out({"type": "assistant", "message": {"id": "i", "content": [{"type": "tool_use", "id": "r1", "name": "Read", "input": {"n": 1, "content": "w" * 30000, "file_path": "C:\\\\\\\\p\\\\\\\\a.png"}}]}})
        out({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "r1", "content": [img, {"type": "text", "text": "KEEP" + "k" * 30000}]}]}, "tool_use_result": {"file": {"base64": "QUJD" * 100000}}})
    out({"type": "assistant", "session_id": "abcdef12-1", "message": {"id": "m", "content": [{"type": "text", "text": "CLAUDE-REPLY"}]}})
    out({"type": "result", "subtype": "success", "session_id": "abcdef12-1"})
''')
if os.name == "nt":
    server.CLAUDE = os.path.join(TMP.name, "claude.bat")
    with open(server.CLAUDE, "w") as f:
        f.write('@"%s" "%s" %%*\n' % (sys.executable, FAKE))
else:
    server.CLAUDE = os.path.join(TMP.name, "claude")
    with open(server.CLAUDE, "w") as f:
        f.write('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, FAKE))
    os.chmod(server.CLAUDE, 0o755)

server.AGENTS_FILE = os.path.join(TMP.name, "agents.json")
with open(server.AGENTS_FILE, "w", encoding="utf-8") as f:
    json.dump({"router": {"fallback": "cl"}, "agents": [
        {"id": "gem", "name": "Gem", "provider": "gemini", "instructions": "GEM-ROLE"},
        {"id": "quota", "provider": "gemini", "model": "quota-flash"},
        {"id": "slow", "provider": "gemini", "model": "slow-flash"},
        {"id": "cl", "name": "Cl"}]}, f)


def graph(message, **kw):
    text = call("/api/chat", dict({"mode": "graph", "message": message, "cwd": TMP.name}, **kw))[1]
    return [json.loads(x[6:]) for x in text.split("\n\n") if x.startswith("data: ")]


def exits(ev):
    return {e["agent"]: e["code"] for e in ev if e["type"] == "agent_exit"}


def route(ev):
    return next(e for e in ev if e["type"] == "route")


class GraphTest(unittest.TestCase):
    def setUp(self):
        base.SEEN.clear()
        with open(providers.KEY_FILE, "w") as f:
            f.write(base.GOOD)

    def test_parallel(self):
        ev = graph("PAIR")
        self.assertEqual([(a["id"], a["task"]) for a in route(ev)["agents"]], [("gem", "T-gem"), ("cl", "T-cl")])
        self.assertEqual(exits(ev), {"gem": 0, "cl": 0})
        self.assertEqual(ev[-1], {"type": "exit", "code": 0})
        kinds = [(e.get("agent"), e["type"]) for e in ev]
        # claude 要等 1 秒：Gemini 先完成，代表兩者是同時跑而不是排隊
        self.assertLess(kinds.index(("gem", "agent_exit")), kinds.index(("cl", "claude")))
        m = base.SEEN[0]["messages"]
        self.assertIn("GEM-ROLE", m[0]["content"])
        self.assertIn("T-gem", m[-1]["content"])
        self.assertEqual(server.RUNS, {})

    def test_failure_is_isolated(self):
        ev = graph("QUOTA")
        self.assertEqual(exits(ev), {"quota": 1, "cl": 0})
        self.assertIn("額度", next(e["text"] for e in ev if e["type"] == "stderr" and e["agent"] == "quota"))
        self.assertEqual(ev[-1]["code"], 1)

    def test_old_format_and_fallback(self):
        self.assertEqual([a["id"] for a in route(graph("OLD"))["agents"]], ["cl"])
        r = route(graph("BAD"))
        self.assertTrue(r["fallback"])
        self.assertEqual([a["id"] for a in r["agents"]], ["cl"])

    def test_direct_with_memory(self):
        ev = graph("第二題", target_agent="gem", agent_history={
            "gem": [{"role": "user", "text": "第一題"}, {"role": "assistant", "text": "答一"}], "cl": "壞資料"})
        self.assertFalse(any(e["type"] == "route_start" for e in ev))
        self.assertTrue(route(ev)["direct"])
        self.assertEqual([m["role"] for m in base.SEEN[0]["messages"]], ["system", "user", "assistant", "user"])

    def test_route_history(self):
        prompt = lambda **kw: json.loads(route(graph("ECHO", **kw))["agents"][0]["task"])
        plain = prompt()
        self.assertNotIn("先前的對話", plain)
        turn = lambda user, *replies: {"user": user, "agents": [{"id": i, "text": t} for i, t in replies]}
        long = "HEAD" + "x" * 9000 + "方案 3：TAIL"
        p = prompt(route_history=[turn("TOO-OLD", ("cl", "a")), turn("U1", ("cl", "y" * 2000)),
                                  turn("U2", ("cl", "{braces}"), ("nobody", "UNKNOWN")), turn("U3", ("gem", "G-ASK"), ("cl", long))])
        self.assertTrue(all(x in p for x in ("U1", "U2", "{braces}", "[gem（Gem）的回覆]\nG-ASK", "HEAD", "方案 3：TAIL", "中間省略", "不要因為訊息很短")))
        self.assertFalse(any(x in p for x in ("TOO-OLD", "UNKNOWN", "y" * 1001, "x" * 8000)))
        self.assertLess(p.index("U1"), p.index("方案 3：TAIL"))
        self.assertLess(p.index("方案 3：TAIL"), p.index("ECHO"))
        for bad in ("x", [1, None], [{"user": 1, "agents": "x"}], [{"agents": [1, {"id": []}, {"id": "nobody"}]}], []):
            self.assertEqual(server.route_history(bad, [{"id": "cl"}]), "")

    def test_no_gpt_agent(self):
        prompt = lambda: json.loads(route(graph("ECHO"))["agents"][0]["task"])
        self.assertIn("只交給 cl，", prompt())
        with open(server.AGENTS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        data["agents"].append({"id": "g", "provider": "openai"})
        old, server.AGENTS_FILE = server.AGENTS_FILE, os.path.join(TMP.name, "agents_gpt.json")
        problem, server.openai_codex.problem = server.openai_codex.problem, lambda: ""
        try:
            with open(server.AGENTS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f)
            self.assertNotIn("目前沒有 ChatGPT agent", prompt())
        finally:
            server.AGENTS_FILE, server.openai_codex.problem = old, problem

    def test_no_key_not_routed(self):
        os.remove(providers.KEY_FILE)
        agents = json.loads(call("/api/agents")[1])["agents"]
        self.assertEqual([bool(a.get("unavailable")) for a in agents], [True, True, True, False])
        self.assertEqual([a["id"] for a in route(graph("PAIR"))["agents"]], ["cl"])

    def test_models(self):
        server.MODELS_CACHE.clear()
        models = lambda ai: json.loads(call("/api/models?ai=" + ai)[1])["models"]
        got = models("claude")
        self.assertEqual([(m["value"], m["name"], m["more"]) for m in got],
                         [("", "Default", False), ("opus", "Opus 9.1", False), ("sonnet", "Sonnet 9", False), ("claude-opus-8", "Opus 8", True)])
        old, server.CLAUDE = server.CLAUDE, os.path.join(TMP.name, "nope")
        try:
            self.assertEqual(models("claude"), got)      # 快取
            server.MODELS_CACHE.clear()
            self.assertEqual(models("claude"), [])       # 查不到就是空的，網頁會用固定清單
        finally:
            server.CLAUDE = old
            server.MODELS_CACHE.clear()
        self.assertEqual(call("/api/models?ai=x")[0], 400)

    def test_images_are_not_forwarded(self):
        for kw in ({"mode": "claude", "model": ""}, {"mode": "graph", "target_agent": "cl"}):
            text = call("/api/chat", dict({"message": "IMAGE", "cwd": TMP.name}, **kw))[1]
            self.assertNotIn("QUJDQUJD", text)
            ev = [json.loads(x[6:]) for x in text.split("\n\n") if x.startswith("data: ")]
            res = [e["data"] for e in ev if e["type"] == "claude" and e["data"]["type"] == "user"][0]["message"]["content"][0]
            image = res["content"][0]
            self.assertEqual(image["text"], "[圖片 a.png，293 KB]")
            with base.urllib.request.urlopen(base.GUI + image["url"]) as response:
                self.assertEqual(response.read(), b"ABC" * 100000)
            inp = [e["data"] for e in ev if e["type"] == "claude" and e["data"]["type"] == "assistant"][0]["message"]["content"][0]["input"]
            self.assertEqual(inp["n"], 1)
            for s, head in ((res["content"][1]["text"], "KEEPk"), (inp["content"], "www")):   # 太長的文字截短並註明
                self.assertTrue(s.startswith(head) and "未存入對話" in s and len(s) < 20100, len(s))
            self.assertEqual(res["tool_use_id"], "r1")

    def test_suggest(self):
        ask = lambda reply: call("/api/suggest", {"user": "100% {x}", "reply": reply})
        self.assertEqual(json.loads(ask("改好了")[1]), {"text": "幫我補上測試"})
        self.assertEqual(json.loads(ask("THANKS")[1]), {"text": ""})
        self.assertEqual(ask("BROKEN")[0], 502)
        self.assertEqual(ask(" ")[0], 400)
        self.assertEqual(ask([])[0], 400)

    def test_stop_all(self):
        out = []
        t0 = time.time()
        t = threading.Thread(target=lambda: out.append(graph("SLOW", run_id="g1")))
        t.start()
        while time.time() - t0 < 6 and not (server.RUNS.get("g1") and len(server.RUNS["g1"].items) == 3):
            time.sleep(0.02)   # 主要 agent + 兩個 agent 都啟動
        call("/api/stop", {"run_id": "g1"})
        t.join(6)
        self.assertLess(time.time() - t0, 7)
        self.assertEqual(exits(out[0]), {"slow": -1, "cl": -1})
        self.assertEqual(out[0][-1]["code"], -1)
        self.assertEqual(server.RUNS, {})


if __name__ == "__main__":
    unittest.main()
