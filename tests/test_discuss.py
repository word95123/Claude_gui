"""AI 討論的測試：Claude 透過 MCP 請 ChatGPT、Gemini 審查方案。全部用假的 AI，不花額度。

  python tests/test_discuss.py
"""
import json
import os
import sys
import threading
import time
import unittest

import test_graph as graph
from test_codex import calls
from test_gemini import CODEX_HOME, GOOD, SEEN, TMP, openai_codex, providers, server

sys.path.insert(0, os.path.join(server.BASE, "tools"))
import ai_mcp  # noqa: E402

# 假的 Claude：把收到的參數與 prompt 記下來，並照 MCP 協定啟動設定檔裡的 server、詢問 Gemini
FAKE = os.path.join(TMP.name, "fake_claude_mcp.py")
with open(FAKE, "w", encoding="utf-8") as f:
    f.write(r'''
import json, os, subprocess, sys
text = sys.stdin.buffer.read().decode("utf-8")
def out(o): print(json.dumps(o), flush=True)
if "路由器" in text:
    ids = ["cl", "cl2"] if "PAIR" in text.split("<<<")[1] else ["cl"]
    out({"result": json.dumps({"reason": "R", "agents": [{"agent": i, "task": "T"} for i in ids]})})
    sys.exit()
if "獨立的審查者" in text:
    json.dump({"prompt": text, "args": sys.argv[1:]}, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "review.json"), "w", encoding="utf-8"))
    print(json.dumps({"result": "Not logged in" if "LOGOUT" in text else "結論：需要修改", "is_error": "LOGOUT" in text}))
    sys.exit()
args, seen = sys.argv[1:], {"prompt": text, "args": sys.argv[1:], "timeout": os.environ.get("MCP_TOOL_TIMEOUT")}
if "--mcp-config" in args:
    path = args[args.index("--mcp-config") + 1]
    seen["path"] = path
    cfg = json.load(open(path, encoding="utf-8"))["mcpServers"]["ai_discuss"]
    seen["cfg"] = cfg
    p = subprocess.Popen([cfg["command"]] + cfg["args"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    def rpc(i, method, params=None):
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}}).encode() + b"\n"); p.stdin.flush()
        return json.loads(p.stdout.readline().decode())["result"]
    seen["init"] = rpc(1, "initialize", {"protocolVersion": "2025-06-18"})
    p.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
    seen["tools"] = [t["name"] for t in rpc(2, "tools/list")["tools"]]
    if "ask_gemini" in seen["tools"]:
        seen["reply"] = rpc(3, "tools/call", {"name": "ask_gemini", "arguments": {"goal": "目標", "proposal": "方案"}})
    p.stdin.close(); seen["exit"] = p.wait(10)
json.dump(seen, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "seen.json"), "w", encoding="utf-8"))
out({"type": "result", "subtype": "success"})
''')
CLAUDE = os.path.join(TMP.name, "claude_mcp" + (".bat" if os.name == "nt" else ""))
with open(CLAUDE, "w") as f:
    f.write('@"%s" "%s" %%*\n' % (sys.executable, FAKE) if os.name == "nt" else '#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, FAKE))
os.chmod(CLAUDE, 0o755)
AGENTS = os.path.join(TMP.name, "agents_discuss.json")
with open(AGENTS, "w", encoding="utf-8") as f:
    json.dump({"router": {"fallback": "cl"}, "agents": [
        {"id": "cl", "name": "Cl", "discuss": True, "instructions": "ROLE"}, {"id": "cl2", "discuss": True, "discuss_rounds": 3},
        {"id": "plain"}, {"id": "gem", "provider": "gemini", "discuss": True}, {"id": "gpt", "provider": "openai"}]}, f)
ASK = {"goal": "目標G", "proposal": "方案P", "context": "背景C"}


def seen():
    with open(os.path.join(TMP.name, "seen.json"), encoding="utf-8") as f:
        return json.load(f)


class DiscussTest(unittest.TestCase):
    def setUp(self):
        SEEN.clear()
        for p in (os.path.join(CODEX_HOME, "calls"), os.path.join(TMP.name, "seen.json")):
            if os.path.exists(p):
                os.remove(p)
        for p in (providers.KEY_FILE, openai_codex.KEY_FILE):
            with open(p, "w") as f:
                f.write(GOOD)
        openai_codex.set_mode("api")
        self.old = server.CLAUDE, server.AGENTS_FILE
        server.CLAUDE, server.AGENTS_FILE = CLAUDE, AGENTS
        os.environ["GEMINI_API_KEY"] = GOOD      # 子行程讀不到測試用的 key 檔

    def tearDown(self):
        server.CLAUDE, server.AGENTS_FILE = self.old
        os.environ.pop("GEMINI_API_KEY", None)

    def reviewers(self, **models):
        return ai_mcp.Reviewers(TMP.name, ["gpt", "gemini"], dict({"gemini": "gemini-3.8-flash"}, **models))

    # ---------- server.py ----------
    def test_whole_flow(self):
        ev = graph.graph("hi", discuss=True)
        self.assertEqual(graph.route(ev)["discuss"], ["ChatGPT", "Gemini"])
        self.assertEqual(ev[-1]["code"], 0)
        s = seen()
        self.assertEqual(s["tools"], ["ask_gpt", "ask_gemini"])
        self.assertEqual(s["reply"], {"content": [{"type": "text", "text": "你好世界"}], "isError": False})
        self.assertEqual(s["exit"], 0)
        self.assertIn("ROLE", s["prompt"])
        self.assertIn("mcp__ai_discuss__ask_gpt", s["prompt"])
        self.assertEqual(s["args"][-2:], ["--allowedTools", "mcp__ai_discuss"])
        self.assertGreater(int(s["timeout"]), ai_mcp.TIMEOUT * 1000)
        self.assertNotIn(GOOD, json.dumps(s["cfg"]))         # key 不寫進設定檔
        self.assertFalse(os.path.exists(s["path"]))          # 執行完就刪掉

    def test_when_not_to_discuss(self):
        for kw in ({}, {"discuss": False}, {"discuss": "yes"}, {"discuss": []}, {"discuss": ["other", {}]}, {"discuss": True, "target_agent": "plain"}):
            self.assertEqual(graph.route(graph.graph("hi", **kw))["discuss"], [], kw)
            self.assertNotIn("--mcp-config", seen()["args"])
            self.assertNotIn("討論", seen()["prompt"])
        self.assertEqual(graph.route(graph.graph("PAIR", discuss=True))["discuss"], [])
        self.assertEqual(graph.route(graph.graph("hi", discuss=True, target_agent="cl"))["discuss"], ["ChatGPT", "Gemini"])

    def test_choose_partners(self):
        for ai, name, other in (("gpt", "ChatGPT", "gemini"), ("gemini", "Gemini", "gpt")):
            self.assertEqual(graph.route(graph.graph("hi", discuss=[ai]))["discuss"], [name])
            s = seen()
            self.assertEqual(s["tools"], ["ask_" + ai])      # 沒選的 AI 連工具都沒有
            self.assertIn("mcp__ai_discuss__ask_" + ai, s["prompt"])
            self.assertNotIn("mcp__ai_discuss__ask_" + other, s["prompt"])

    def test_review_models(self):
        ev = graph.graph("hi", discuss=True, target_agent="cl", model="opus", discuss_models={"gpt": "gpt-x", "gemini": "gemini-3.8-flash", "claude": "", "other": "-x"})
        self.assertEqual(graph.route(ev)["discuss_models"], {"gpt": "gpt-x", "gemini": "gemini-3.8-flash"})
        s = seen()
        opt = lambda args, name: args[args.index(name) + 1] if name in args else None
        self.assertEqual((opt(s["cfg"]["args"], "--gpt-model"), opt(s["cfg"]["args"], "--gemini-model")), ("gpt-x", "gemini-3.8-flash"))
        self.assertEqual(SEEN[-1]["model"], "gemini-3.8-flash")
        self.assertEqual(opt(s["args"], "--model"), "opus")                      # 執行工作的模型不受影響
        r = graph.route(graph.graph("hi", discuss=True, target_agent="cl"))      # 沒選：維持預設
        self.assertEqual(r["discuss_models"], {"gpt": "", "gemini": server.GEMINI_AGENT_MODEL})
        self.assertIsNone(opt(seen()["cfg"]["args"], "--gpt-model"))
        graph.graph("hi", discuss=["claude"], target_agent="cl", model="gpt:", discuss_models={"claude": "opus[1m]"})
        self.assertIn("--claude-model", " ".join(calls()[-1]["args"]))
        self.assertIn("opus[1m]", " ".join(calls()[-1]["args"]))
        for bad in ("-x", "a b", "a;b", ["x"], 1, "x" * 200):
            code, text = graph.call("/api/chat", {"mode": "graph", "message": "hi", "cwd": TMP.name, "discuss_models": {"gpt": bad}})[:2]
            self.assertEqual(code, 400, bad)
            self.assertIn("模型名稱不合法", json.loads(text)["error"])

    def test_gpt_lead(self):
        kw = dict(model="gpt:gpt-6.1", agent_sessions={"cl": "abcdef12-1111", "cl@gpt": "codex:01a2bbce-e203-7e23-987b-b3ead8a54cb8"})
        ev = graph.graph("hi", discuss=["claude", "gpt", "gemini"], **kw)
        r = graph.route(ev)
        self.assertEqual((r["agents"][0]["id"], r["agents"][0]["provider"]), ("cl", "openai"))
        self.assertEqual(r["discuss"], ["Claude", "Gemini"])     # 不會審查自己
        c, = calls()
        args = " ".join(c["args"])
        self.assertIn("-m gpt-6.1", args)
        self.assertIn("resume 01a2bbce", args)                   # 用 GPT 自己的 session，不是 Claude 的
        for t in ("mcp_servers.ai_discuss.command=", "mcp_servers.ai_discuss.tool_timeout_sec=420", "claude,gemini", "GEMINI_API_KEY"):
            self.assertIn(t, args)
        self.assertNotIn(GOOD, args)
        self.assertIn("mcp__ai_discuss__ask_claude", c["prompt"])
        self.assertIn("只審查一次", c["prompt"])
        self.assertEqual(ev[-1]["code"], 0)
        self.assertEqual(graph.route(graph.graph("hi", discuss=False, **kw))["discuss"], [])
        self.assertNotIn("mcp_servers", " ".join(calls()[-1]["args"]))

    def test_permissions_are_separate(self):
        gpt, cl = {"provider": "openai"}, {"provider": "claude"}
        def pm(agent, model, c, g, direct=False):
            return server.agent_permission({"model": model, "permission_mode": "plan", "permissions": {"claude": c, "gpt": g}}, agent, direct)
        by, ro, ed = "bypassPermissions", "default", "acceptEdits"
        self.assertEqual(pm(cl, "opus", by, ro), by)
        self.assertEqual(pm(gpt, "gpt:", by, ro), ro)            # Claude 的全部允許不會跟到 GPT
        self.assertEqual(pm(cl, "gpt:", by, ro), ro)             # GPT 主導時固定用 Claude 的 agent：取較嚴格的
        self.assertEqual(pm(cl, "gpt:", by, ro, True), ro)       # 直接對它說話也一樣
        self.assertEqual(pm(cl, "gpt:", ed, by), ed)
        self.assertEqual(pm(gpt, "opus", ro, by), ro)            # 自動分派給外部的 ChatGPT
        self.assertEqual(pm(gpt, "opus", ro, by, True), by)      # 直接對它說話：照畫面上的 GPT 權限
        self.assertEqual(pm(cl, "opus", ["x"], by), ro)
        self.assertEqual(server.agent_permission({"model": "gpt:", "permission_mode": ed}, gpt), ed)   # 舊版網頁
        for g, box in ((ro, "read-only"), (ed, "workspace-write")):
            graph.graph("hi", model="gpt:", target_agent="cl", permission_mode=by, permissions={"claude": by, "gpt": g})
            args = calls()[-1]["args"]
            self.assertEqual(args[args.index("-s") + 1], box)
            self.assertNotIn("--ignore-user-config", args)       # 執行工作時仍用使用者自己的設定
        graph.graph("hi", target_agent="cl", permission_mode=ro, permissions={"claude": by, "gpt": ro})
        self.assertIn(by, seen()["args"])

    def test_follow(self):
        with open(AGENTS, encoding="utf-8") as f:
            data = json.load(f)
        data["agents"].append({"id": "img", "allowed_tools": ["Bash(x)"]})
        path = os.path.join(TMP.name, "agents_follow.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        server.AGENTS_FILE = path
        agents = server.load_agents()["agents"]
        who = lambda m: {a["id"]: a["provider"] for a in server.lead_agents(agents, m)}
        self.assertEqual(who("gpt:"), {"cl": "openai", "cl2": "openai", "plain": "openai", "gem": "gemini", "gpt": "openai", "img": "claude"})
        self.assertEqual(set(who("opus").values()), {"claude", "gemini", "openai"})
        self.assertEqual(who("opus")["cl"], "claude")

    def test_mcp_result(self):
        tr = openai_codex.Translator(False)
        item = {"id": "i", "type": "mcp_tool_call", "server": "ai_discuss", "tool": "ask_claude", "status": "completed",
                "result": {"content": [{"type": "text", "text": "結論：同意"}], "isError": False}}
        use, res = [e["data"]["message"]["content"][0] for e in tr.feed({"type": "item.completed", "item": item})]
        self.assertEqual((use["name"], res["content"], res["is_error"]), ("mcp__ai_discuss__ask_claude", "結論：同意", False))
        item.update(id="j", result={"content": [{"type": "text", "text": "x"}], "isError": True})
        self.assertTrue(tr.feed({"type": "item.completed", "item": item})[1]["data"]["message"]["content"][0]["is_error"])

    def test_partners(self):
        agents = server.load_agents()["agents"]
        self.assertEqual([a["discuss"] for a in agents], [True, True, False, False, False])
        ids = lambda local=True: [p[0] for p in server.discuss_partners(agents, local)]
        self.assertEqual(ids(), ["gpt", "gemini"])
        os.remove(openai_codex.KEY_FILE)
        self.assertEqual(ids(), ["gemini"])
        os.environ.pop("GEMINI_API_KEY")
        os.remove(providers.KEY_FILE)
        self.assertEqual(ids(), [])
        openai_codex.set_mode("subscription")
        with open(os.path.join(CODEX_HOME, "login"), "w") as f:
            f.write("Logged in using ChatGPT")
        openai_codex._status["at"] = 0
        try:
            self.assertEqual(ids(), ["gpt"])
            self.assertEqual(ids(False), [])     # 訂閱只給這台電腦用
        finally:
            os.remove(os.path.join(CODEX_HOME, "login"))
            openai_codex._status["at"] = 0

    # ---------- tools/ai_mcp.py ----------
    def test_gpt_is_read_only_and_asked_once(self):
        r = self.reviewers(gpt="gpt-6.1")
        self.assertEqual(r.ask("gpt", ASK), ("GPT-REPLY", False))
        text, bad = r.ask("gpt", ASK)      # 不同意也不能再送審
        self.assertTrue(bad and "到達上限" in text)
        a, = calls()
        self.assertEqual(a["args"][a["args"].index("-s") + 1], "read-only")
        self.assertEqual(a["args"][a["args"].index("-m") + 1], "gpt-6.1")
        for t in ("目標G", "方案P", "背景C", "結論：同意"):
            self.assertIn(t, a["prompt"])
        self.assertNotIn("resume", a["args"])
        self.assertIn("--ignore-user-config", a["args"])      # 不載入使用者另外裝的 MCP

    def test_rounds(self):
        r = ai_mcp.Reviewers(TMP.name, ["gpt", "gemini"], {}, 3)
        got, replies = [], ["結論：需要修改\nFIX-1", "**結論：不建議**\nFIX-2", "結論：同意"]
        r.gpt = lambda text: got.append(text) or replies[len(got) - 1]
        ask = lambda p, ai="gpt": r.ask(ai, dict(ASK, proposal=p))
        self.assertEqual(ask("A"), ("結論：需要修改\nFIX-1\n\n(第 1 次審查，最多 3 次)", False))
        text, bad = ask("A")                                     # 沒有修改就不送，也不計次
        self.assertTrue(bad and text.startswith(ai_mcp.REFUSED) and "跟上次一樣" in text, text)
        self.assertFalse(ask("B")[1])
        self.assertIn("第 3 次", ask("C")[0])
        self.assertEqual(len(got), 3)
        self.assertNotIn("再次送審", got[0])
        self.assertTrue("第 2 次" in got[1] and "FIX-1" in got[1] and "FIX-2" in got[2] and "FIX-1" not in got[2])
        self.assertIn("已經同意", ask("D")[0])
        r = ai_mcp.Reviewers(TMP.name, ["gpt", "gemini"], {}, 2)
        r.gpt = lambda text: "結論：需要修改"
        r.gemini = lambda text: (_ for _ in ()).throw(OSError("壞了"))
        self.assertEqual([ask(p)[1] for p in "ABC"], [False, False, True])
        self.assertIn("到達上限", ask("D")[0])
        self.assertIn("壞了", ask("A", "gemini")[0])             # 失敗不重試，原因也要說對
        self.assertIn("未送審：Gemini 這次無法參與", ask("B", "gemini")[0])
        r = ai_mcp.Reviewers(TMP.name, ["gpt"], {}, 3)           # 同時問同一個 AI
        r.gpt = lambda text: got.append(ask("Z")) or "結論：同意"
        self.assertFalse(ask("Y")[1])
        self.assertIn("還在審查中", got[-1][0])

    def test_rounds_setting(self):
        for value, want in ((3, 3), (0, 1), (99, 5), (True, 1), ("3", 1), (None, 1)):
            path = os.path.join(TMP.name, "agents_rounds.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"agents": [{"id": "cl", "discuss": True, "discuss_rounds": value}]}, f)
            server.AGENTS_FILE = path
            self.assertEqual(server.load_agents()["agents"][0]["discuss_rounds"], want, value)
        server.AGENTS_FILE = AGENTS
        for agent, n, words in (("cl", "1", "只審查一次"), ("cl2", "3", "最多審查 3 次")):
            graph.graph("hi", discuss=True, target_agent=agent)
            args = seen()["cfg"]["args"]
            self.assertEqual(args[args.index("--rounds") + 1], n)
            self.assertIn(words, seen()["prompt"])
        graph.graph("hi", discuss=True, target_agent="cl2", model="gpt:")
        self.assertIn("最多審查 3 次", calls()[-1]["prompt"])
        self.assertIn("--rounds", " ".join(calls()[-1]["args"]))

    def test_gemini_is_asked_once(self):
        r = self.reviewers()
        self.assertEqual(r.ask("gemini", ASK), ("你好世界", False))
        self.assertTrue(r.ask("gemini", ASK)[1])
        self.assertEqual(len(SEEN), 1)

    def test_claude_reviewer(self):
        ask = lambda **kw: ai_mcp.Reviewers(TMP.name, ["claude"], {"claude": CLAUDE}).ask("claude", dict(ASK, **kw))
        self.assertEqual(ask(), ("結論：需要修改", False))
        with open(os.path.join(TMP.name, "review.json"), encoding="utf-8") as f:
            s = json.load(f)
        self.assertEqual(s["args"][s["args"].index("--tools") + 1], "Read,Grep,Glob")   # 不能改檔或執行指令
        self.assertIn("--safe-mode", s["args"])                                         # 不載入 hooks、plugin
        self.assertIn("--strict-mcp-config", s["args"])                                 # 不會再去找別的 AI
        self.assertIn("方案P", s["prompt"])
        self.assertNotIn("--model", s["args"])
        r = ai_mcp.Reviewers(TMP.name, ["claude"], {"claude": CLAUDE, "claude_model": "haiku"}, 3)
        text, bad = r.ask("claude", dict(ASK, context="LOGOUT"))
        self.assertTrue(bad and "模型 haiku" in text, text)
        with open(os.path.join(TMP.name, "review.json"), encoding="utf-8") as f:
            args = json.load(f)["args"]
        self.assertEqual(args[args.index("--model") + 1], "haiku")
        self.assertNotIn("--fallback-model", args)
        self.assertTrue(r.ask("claude", dict(ASK, context="again"))[0].startswith(ai_mcp.REFUSED))   # 不能用就不再試
        text, bad = ask(context="LOGOUT")
        self.assertTrue(bad and "Not logged in" in text, text)

    def test_errors_are_reported(self):
        r = self.reviewers(gemini="quota-flash")
        text, bad = r.ask("gemini", ASK)
        self.assertTrue(bad and "額度" in text, text)
        text, bad = r.ask("gpt", dict(ASK, proposal="LIMIT"))
        self.assertTrue(bad and "額度" in text, text)
        self.assertTrue(r.ask("gpt", {"goal": "x"})[1])
        self.assertTrue(r.ask("gpt", dict(ASK, context="x" * ai_mcp.MAX_CHARS))[1])

    def test_secrets_are_hidden(self):
        key = "sk-" + "a1B2" * 8
        self.reviewers().ask("gemini", dict(ASK, context="k=%s\n-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\nTAIL" % key))
        sent = SEEN[0]["messages"][-1]["content"]
        self.assertNotIn(key, sent)
        self.assertNotIn("abc", sent)
        self.assertIn("TAIL", sent)

    def test_close_stops_running(self):
        r, out = self.reviewers(), []
        t = threading.Thread(target=lambda: out.append(r.ask("gpt", dict(ASK, proposal="SLOW"))))
        t0 = time.time()
        t.start()
        while not calls() and time.time() - t0 < 8:
            time.sleep(0.05)
        r.close()
        t.join(8)
        self.assertLess(time.time() - t0, 15)
        self.assertTrue(out and out[0][1])

    def test_protocol(self):
        r = self.reviewers()
        self.assertIsNone(ai_mcp.answer(r, {"method": "notifications/initialized"}))
        self.assertEqual(ai_mcp.answer(r, {"id": 1, "method": "nope"})["error"]["code"], -32601)
        self.assertEqual(ai_mcp.answer(r, {"id": 1, "method": "tools/call", "params": {"name": "ask_x"}})["error"]["code"], -32602)
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in ai_mcp.answer(r, {"id": 1, "method": "tools/list"})["result"]["tools"]))


if __name__ == "__main__":
    unittest.main()
