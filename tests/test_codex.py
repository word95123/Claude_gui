"""ChatGPT (Codex CLI) 的測試：假的 codex + 模擬的 OpenAI，不需要帳號、不花額度。

  python tests/test_codex.py
"""
import json
import os
import threading
import time
import unittest
import urllib.request
from unittest.mock import patch

import test_graph as graph
from test_gemini import CODEX_HOME, GOOD, TMP, call, chat, openai_codex, put, server


def calls():
    try:
        with open(os.path.join(CODEX_HOME, "calls"), encoding="utf-8") as f:
            return [json.loads(x) for x in f]
    except OSError:
        return []


def gpt(message="hi", **kw):
    return chat(**dict({"model": "gpt:", "message": message}, **kw))[1]


def data(ev, kind):
    return [e["data"] for e in ev if e["type"] == "claude" and e["data"]["type"] == kind]


def status():
    return json.loads(call("/api/openai?refresh=1")[1])


class CodexTest(unittest.TestCase):
    def setUp(self):
        for n in ("login", "approve", "calls"):
            if os.path.exists(os.path.join(CODEX_HOME, n)):
                os.remove(os.path.join(CODEX_HOME, n))
        with open(openai_codex.KEY_FILE, "w") as f:
            f.write(GOOD)
        openai_codex.set_mode("api")
        openai_codex._status["at"] = 0
        openai_codex._totals.clear()
        openai_codex._models.update(key=None, at=0, data=[])

    def login(self, text="Logged in using ChatGPT"):
        put(os.path.join("codex_home", "login"), text.encode())
        openai_codex._status["at"] = 0

    def test_slash_commands(self):
        for text, want in (("/mcp", "mcp list"), ("/mcp get x", "mcp get x"), ("/plugin", "plugin marketplace list"),
                           ("/marketplace add a/b", "plugin marketplace add a/b"), ("/DOCTOR", "doctor")):
            ev = gpt(text)
            out = "".join(e["text"] for e in ev if e["type"] == "output")
            self.assertIn("$ codex %s\n" % want, out)
            self.assertIn("CODEX " + want, out)
            self.assertEqual(ev[-1], {"type": "exit", "code": 0})
        self.login()
        self.assertIn("Logged in using ChatGPT", "".join(e.get("text", "") for e in gpt("/status")))
        self.assertIn("GPT CLI", gpt("/help")[1]["text"])
        code, res = chat(model="gpt:", message="/compact")
        self.assertEqual(code, 400)
        self.assertIn("/compact", res["error"])
        self.assertEqual(calls(), [])                # 都沒有呼叫模型
        gpt("/usr/bin 是什麼？")                      # 路徑不是指令
        self.assertEqual(len(calls()), 1)

    def test_key(self):
        os.remove(openai_codex.KEY_FILE)
        self.assertEqual(status()["problem"], "尚未設定 key")
        code, text = call("/api/openai/key", {"key": "bad-key-1234567890"})
        self.assertEqual(code, 400)
        self.assertNotIn("bad-key", text)
        self.assertFalse(os.path.exists(openai_codex.KEY_FILE))
        code, text = call("/api/openai/key", {"key": GOOD})
        self.assertEqual(code, 200)
        self.assertNotIn(GOOD, text)
        self.assertEqual(json.loads(text)["models"], ["gpt-6.1", "gpt-5-codex"])
        call("/api/openai/key", {"key": ""})
        self.assertFalse(os.path.exists(openai_codex.KEY_FILE))

    def test_only_local(self):
        self.assertEqual(call("/api/openai/mode", {"mode": "subscription"}, {"Origin": "http://evil.example"})[0], 403)
        self.login()
        openai_codex.set_mode("subscription")
        old, server.Handler._is_local = server.Handler._is_local, lambda self: False
        try:
            self.assertEqual(call("/api/openai/mode", {"mode": "api"})[0], 403)
            self.assertEqual(call("/api/openai/login", {})[0], 403)
            self.assertEqual(gpt()[-1]["code"], 1)
        finally:
            server.Handler._is_local = old
        self.assertEqual(calls(), [])

    def test_api_run(self):
        put("a.png", b"x")
        put("n.txt", b"x")
        ev = gpt(files=["a.png", "n.txt"], skill="SKILL")
        self.assertEqual(ev[-1], {"type": "exit", "code": 0})
        self.assertFalse(any(e["type"] == "stderr" for e in ev))   # 重連與警告不算錯誤
        c = calls()[0]
        self.assertEqual(c["key"], GOOD)
        self.assertEqual(os.path.realpath(c["cwd"]), os.path.realpath(TMP.name))
        self.assertIn("--image=" + os.path.join(TMP.name, "a.png"), c["args"])
        self.assertIn("n.txt", c["prompt"])
        self.assertIn("SKILL", c["prompt"])
        blocks = [b for d in data(ev, "assistant") for b in d["message"]["content"]]
        self.assertEqual([b.get("name") or b.get("text") for b in blocks], ["Shell", "Edit", "GPT-REPLY"])
        self.assertTrue(data(ev, "user")[0]["message"]["content"][0]["is_error"])
        self.assertEqual(server.RUNS, {})

    def test_permissions(self):
        for pm, box in (("default", "read-only"), ("plan", "read-only"), ("acceptEdits", "workspace-write"),
                        ("bypassPermissions", "danger-full-access"), ("亂填", "read-only")):
            gpt(permission_mode=pm)
            args = calls()[-1]["args"]
            self.assertEqual(args[args.index("-s") + 1], box)

    def test_resume_and_usage(self):
        ev = gpt()
        sid = data(ev, "system")[0]["session_id"]
        self.assertEqual(data(ev, "result")[0]["usage"],
                         {"input_tokens": 60, "cache_read_input_tokens": 40, "output_tokens": 10})
        ev = gpt(session_id=sid, model="gpt:gpt-6.1")
        self.assertEqual(["系統說明" in c["prompt"] for c in calls()], [os.name == "nt", False])
        self.assertEqual(calls()[-1]["args"][-3:], ["resume", sid[len("codex:"):], "-"])
        self.assertIn("gpt-6.1", calls()[-1]["args"])
        self.assertEqual(data(ev, "result")[0]["usage"]["input_tokens"], 60)   # 只算這一輪，不是累計
        openai_codex._totals.clear()                                          # 伺服器重啟後不知道之前的累計
        self.assertIsNone(data(gpt(session_id=sid), "result")[0]["usage"])
        gpt(session_id="abcdef12-1")                                          # Claude 的 session 不能拿來用
        self.assertNotIn("resume", calls()[-1]["args"])

    def test_subscription_never_uses_key(self):
        openai_codex.set_mode("subscription")
        self.assertIn("尚未登入", [e for e in gpt() if e["type"] == "stderr"][0]["text"])
        self.login("Logged in using an API key - sk-***abc")
        self.assertEqual(status()["login"], "apikey")
        self.assertEqual(gpt()[-1]["code"], 1)
        self.assertEqual(calls(), [])
        self.login()
        os.environ["OPENAI_API_KEY"] = "sk-env"
        try:
            self.assertEqual(gpt()[-1]["code"], 0)
            self.assertEqual((calls()[0]["key"], calls()[0]["openai"]), (None, None))
            text = [e for e in gpt("LIMIT") if e["type"] == "stderr"][0]["text"]
        finally:
            del os.environ["OPENAI_API_KEY"]
        self.assertIn("訂閱額度已用完", text)
        self.assertEqual(openai_codex.mode(), "subscription")   # 不會自動改用 API

    def test_login(self):
        call("/api/openai/mode", {"mode": "subscription"})
        self.assertTrue(json.loads(call("/api/openai/login", {})[1])["logging_in"])
        t0 = time.time()
        while not status()["login_url"] and time.time() - t0 < 5:
            time.sleep(0.05)
        self.assertTrue(status()["login_url"].startswith("https://auth.openai.com/"))
        put(os.path.join("codex_home", "approve"), b"")
        while status()["logging_in"] and time.time() - t0 < 8:
            time.sleep(0.05)
        self.assertEqual((status()["login"], status()["problem"]), ("chatgpt", ""))

    def test_cancel_login(self):
        call("/api/openai/login", {})
        call("/api/openai/cancel", {})
        t0 = time.time()
        while openai_codex.logging_in() and time.time() - t0 < 5:
            time.sleep(0.05)
        self.assertFalse(status()["logging_in"])
        self.assertEqual(status()["login_error"], "已取消登入")

    def test_bad_model_and_stop(self):
        self.assertEqual(chat(model="gpt:--x")[0], 400)
        out, t0 = [], time.time()
        t = threading.Thread(target=lambda: out.append(gpt("SLOW", run_id="c1")))
        t.start()
        while not calls() and time.time() - t0 < 8:
            time.sleep(0.02)
        call("/api/stop", {"run_id": "c1"})
        t.join(6)
        self.assertEqual(out[0][-1]["code"], -1)
        self.assertEqual(server.RUNS, {})

    def test_graph_agent(self):
        old, server.AGENTS_FILE = server.AGENTS_FILE, os.path.join(TMP.name, "codex_agents.json")
        with open(server.AGENTS_FILE, "w", encoding="utf-8") as f:
            json.dump({"router": {}, "agents": [{"id": "chatgpt", "name": "ChatGPT", "provider": "openai",
                                                 "instructions": "GPT-ROLE"}, {"id": "cl"}]}, f)
        try:
            ev = graph.graph("問題", target_agent="chatgpt", permission_mode="acceptEdits",
                             agent_sessions={"chatgpt": "abcdef12-1"})   # 舊對話留下的 Claude session
            self.assertEqual(graph.exits(ev), {"chatgpt": 0})
            self.assertIn("GPT-ROLE", calls()[0]["prompt"])
            self.assertIn("workspace-write", calls()[0]["args"])
            self.assertNotIn("resume", calls()[0]["args"])
            os.remove(openai_codex.KEY_FILE)
            self.assertEqual(json.loads(call("/api/agents")[1])["agents"][0]["unavailable"], "尚未設定 key")
        finally:
            server.AGENTS_FILE = old

    def test_image_agent(self):
        """圖片處理：Claude 只多放行寫入 uploads/；GPT 生成的圖片複製到 uploads/ 並顯示，續聊時不重複"""
        old, server.AGENTS_FILE = server.AGENTS_FILE, os.path.join(TMP.name, "image_agents.json")
        with open(server.AGENTS_FILE, "w", encoding="utf-8") as f:
            json.dump({"router": {}, "agents": [{"id": "image", "images": True}, {"id": "cl"}]}, f)
        folder = os.path.join(CODEX_HOME, "generated_images", "01a2bbce-e203-7e23-987b-b3ead8a54cb8")
        texts = lambda ev: [c["text"] for d in data(ev, "assistant") for c in d["message"]["content"] if c["type"] == "text"]
        try:
            agents = server.load_agents()["agents"]
            self.assertTrue(agents[0]["follow"])
            handler = server.Handler.__new__(server.Handler)
            handler._tmp_files = []
            self.assertIn(server.uploads_rule(), handler.claude_cmd({}, None, agents[0]))
            self.assertNotIn(server.uploads_rule(), handler.claude_cmd({}, None, agents[1]))
            with patch.object(server, "UPLOADS", "E:\\a b\\uploads"), patch.object(server.os.path, "abspath", lambda p: p):
                self.assertEqual(server.uploads_rule(), "Edit(//e/a b/uploads/**)")
            with patch.dict(os.environ, {"CODEX_HOME": CODEX_HOME}):
                real = openai_codex.generated_images
                made = []

                def generated(session):      # 第一次查詢 (執行前) 之後才出現圖片
                    res = real(session)
                    if not made:
                        made.append(1)
                        os.makedirs(folder)
                        with open(os.path.join(folder, "exec-1.png"), "wb") as f:
                            f.write(b"PNGDATA")
                    return res
                with patch.object(openai_codex, "generated_images", generated):
                    ev = graph.graph("畫圖", target_agent="image", model="gpt:")
                url = next(t for t in texts(ev) if "/uploads/" in t).split("(")[1].rstrip(")")
                self.assertEqual(call(url)[1], "PNGDATA")
                self.assertEqual(ev[-1]["code"], 0)
                sid = openai_codex.SESSION + os.path.basename(folder)
                ev = graph.graph("再說明", target_agent="image", model="gpt:", agent_sessions={"image@gpt": sid})
                self.assertIn("resume", calls()[-1]["args"])
                self.assertFalse([t for t in texts(ev) if "/uploads/" in t])
            self.assertEqual(openai_codex.generated_images("codex:../../etc"), [])
        finally:
            server.AGENTS_FILE = old

    def test_svg_upload(self):
        put("pic.svg", b"<svg/>")
        with urllib.request.urlopen(urllib.request.Request(graph.base.GUI + "/uploads/pic.svg")) as r:
            self.assertEqual(r.headers["Content-Type"], "image/svg+xml")
            self.assertEqual(r.headers["Content-Disposition"], "attachment")

    def test_catalog(self):
        with open(openai_codex.KEY_FILE, "w") as f:
            f.write(GOOD)
        openai_codex.set_mode("api")
        self.assertEqual([(m["value"], m["name"], m["default"]) for m in openai_codex.catalog()],
                         [("gpt-6.1", "GPT-6.1 Name", True), ("gpt-x", "GPT X", False)])
        os.remove(openai_codex.KEY_FILE)
        self.assertEqual(openai_codex.catalog(), [])

    def test_long_output_is_shortened(self):
        old = openai_codex.Translator._tool
        with patch.object(openai_codex.Translator, "_tool", staticmethod(lambda it: (old(it)[0], {"command": "c" * 30000}) if old(it) else None)):
            ev = gpt()
        cmd = data(ev, "assistant")[0]["message"]["content"][0]["input"]["command"]
        self.assertTrue(len(cmd) < 20100 and "未存入對話" in cmd)

    def test_usage_limits(self):
        def get(q=""):
            code, text = call("/api/usage?ai=gpt" + q)
            return code, json.loads(text)
        code, d = get()
        self.assertEqual((code, d["limits"]), (200, []))      # API key 沒有額度
        self.assertIn("API key", d["note"])
        openai_codex.set_mode("subscription")
        self.assertEqual(get()[0], 502)                       # 還沒登入
        self.login()
        code, d = get("&refresh=1")
        self.assertEqual(code, 200, d)
        self.assertEqual([(x["label"], x["percent"], bool(x["resets"])) for x in d["limits"]],
                         [("目前工作階段 (5 小時)", 12, True), ("本週", 75, False), ("Extra · 1 天", 3, False)])
        self.assertNotIn("ACCT", json.dumps(d))               # 帳號識別碼不送到網頁
        self.assertEqual(calls(), [])                         # 沒有呼叫模型
        old, openai_codex._app_server = openai_codex._app_server, lambda *a, **k: {"id": 1, "error": {"message": "BAD"}}
        try:
            self.assertEqual(get()[1], d)                     # 快取
            self.assertEqual(get("&refresh=1"), (502, {"error": "BAD"}))
        finally:
            openai_codex._app_server = old
        old, server.Handler._is_local = server.Handler._is_local, lambda self: False
        try:
            self.assertEqual(get()[0], 403)
        finally:
            server.Handler._is_local = old
        self.assertEqual(call("/api/usage?ai=x")[0], 400)


if __name__ == "__main__":
    unittest.main()
