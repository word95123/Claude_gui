"""Gemini 聊天的測試：用本機模擬的 Gemini 伺服器，不需要 API key、不會連到 Google。

  python tests/test_gemini.py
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SEEN = []          # 模擬伺服器收到的請求
GOOD = "good-key-1234567890"


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def ok(self):
        if self.headers.get("Authorization") == "Bearer " + GOOD:
            return True
        self.reply(400, [{"error": {"code": 400, "message": "API key not valid."}}])

    def do_GET(self):
        if self.ok():
            self.reply(200, {"data": [{"id": "models/" + n} for n in (
                "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.1-pro", "gemini-3.1-flash-image", "gemini-omni-1.2-flash", "gemini-2.5-flash",
                "gemini-flash-latest", "gemini-3-flash-preview", "gemini-embedding-001")]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(body)
        if not self.ok():
            return
        if body["model"] == "quota-flash":
            return self.reply(429, {"error": {"code": 429, "message": "Quota exceeded"}})
        self.send_response(200)
        self.end_headers()

        def send(o):
            self.wfile.write(("data: " + json.dumps(o) + "\n\n").encode())
            self.wfile.flush()
        send({"choices": [{"delta": {"content": "你好"}}]})
        if body["model"] == "slow-flash":
            time.sleep(8)
        send({"choices": [{"delta": {"content": "世界"}, "finish_reason": "stop"}],
              "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 20}})
        self.wfile.write(b"data: [DONE]\n\n")


def serve(handler):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return "http://127.0.0.1:%d" % s.server_address[1]


for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
    os.environ.pop(k, None)
os.environ["GEMINI_BASE_URL"] = serve(Fake)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import openai_codex  # noqa: E402
import providers  # noqa: E402
import server  # noqa: E402

TMP = tempfile.TemporaryDirectory()
providers.KEY_FILE = os.path.join(TMP.name, "gemini_key.txt")   # 不碰使用者真正的 key 與上傳檔
server.UPLOADS = TMP.name


# ChatGPT 也完全隔離：假的 codex、模擬的 OpenAI、暫存的 key 與設定
class FakeOpenAI(Fake):
    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer " + GOOD:
            return self.reply(401, {"error": {"message": "Incorrect API key"}})
        self.reply(200, {"data": [{"id": n} for n in ("gpt-5-codex", "gpt-6.1", "gpt-4o", "gpt-6.1-2026-01-01",
                                                      "gpt-image-1", "gpt-5-search-api", "text-embedding-3-small")]})


os.environ.pop("OPENAI_API_KEY", None)
CODEX_HOME = os.environ["FAKE_CODEX_HOME"] = os.path.join(TMP.name, "codex_home")
os.mkdir(CODEX_HOME)
openai_codex.API = serve(FakeOpenAI)
openai_codex.KEY_FILE = os.path.join(TMP.name, "openai_key.txt")
openai_codex.SETTINGS_FILE = os.path.join(TMP.name, "openai_settings.json")
CODEX = os.path.join(TMP.name, "codex.bat" if os.name == "nt" else "codex")
_fake = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_codex.py")
with open(CODEX, "w") as f:
    f.write('@"%s" "%s" %%*\n' % (sys.executable, _fake) if os.name == "nt"
            else '#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, _fake))
os.chmod(CODEX, 0o755)
openai_codex.find_codex = lambda: CODEX
server.Handler.log_message = lambda *a: None
GUI = serve(server.Handler)


def call(path, body=None, headers=None):
    req = urllib.request.Request(GUI + path, data=None if body is None else json.dumps(body).encode(),
                                 headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def chat(**kw):
    body = dict({"mode": "claude", "model": "gemini:gemini-3.8-flash", "message": "hi", "cwd": TMP.name}, **kw)
    code, text = call("/api/chat", body)
    if code != 200:
        return code, json.loads(text)
    return code, [json.loads(x[6:]) for x in text.split("\n\n") if x.startswith("data: ")]


def put(name, data):
    with open(os.path.join(TMP.name, name), "wb") as f:
        f.write(data)


class GeminiTest(unittest.TestCase):
    def setUp(self):
        SEEN.clear()
        providers._models.update(key=None, at=0, data=None)
        with open(providers.KEY_FILE, "w") as f:
            f.write(GOOD)

    def test_key_lifecycle(self):
        os.remove(providers.KEY_FILE)
        self.assertFalse(json.loads(call("/api/gemini")[1])["configured"])
        code, text = call("/api/gemini/key", {"key": "bad-key-1234567890"})
        self.assertEqual(code, 400)
        self.assertNotIn("bad-key", text)
        self.assertFalse(os.path.exists(providers.KEY_FILE))
        code, text = call("/api/gemini/key", {"key": GOOD})
        self.assertEqual(code, 200)
        self.assertNotIn(GOOD, text)
        self.assertNotIn(GOOD, call("/api/gemini")[1])
        self.assertEqual(json.loads(text)["models"], [
            "gemini-flash-latest", "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3-flash-preview"])
        call("/api/gemini/key", {"key": ""})
        self.assertFalse(os.path.exists(providers.KEY_FILE))

    def test_cross_origin_key_rejected(self):
        self.assertEqual(call("/api/gemini/key", {"key": ""}, {"Origin": "http://evil.example"})[0], 403)
        self.assertTrue(os.path.exists(providers.KEY_FILE))
        self.assertEqual(call("/api/gemini/key", {"key": GOOD}, {"Origin": GUI})[0], 200)

    def test_stream(self):
        code, ev = chat(skill="用中文")
        self.assertEqual(code, 200)
        deltas = [e["data"]["event"]["delta"]["text"] for e in ev if e["type"] == "claude"
                  and e["data"].get("event", {}).get("type") == "content_block_delta"]
        self.assertEqual("".join(deltas), "你好世界")
        result = [e["data"] for e in ev if e["type"] == "claude" and e["data"]["type"] == "result"][0]
        self.assertEqual(result["usage"]["output_tokens"], 10)
        self.assertEqual(ev[-1], {"type": "exit", "code": 0})
        self.assertEqual(SEEN[0]["messages"][0]["role"], "system")
        self.assertEqual(server.RUNS, {})

    def test_history_and_attachments(self):
        put("a.png", b"\x89PNG")
        put("n.txt", "筆記".encode())
        chat(message="第二題", files=["n.txt"], history=[
            {"role": "user", "text": "第一題", "files": ["a.png", "../server.py"]},
            {"role": "assistant", "text": "答一"}, "壞資料"])
        m = SEEN[0]["messages"]
        self.assertEqual([x["role"] for x in m], ["user", "assistant", "user"])
        self.assertTrue(m[0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertIn("筆記", m[2]["content"])

    def test_long_history_dropped(self):
        chat(history=[{"role": "user", "text": "x" * providers.MAX_CHARS}, {"role": "assistant", "text": "短"}])
        self.assertEqual([x["role"] for x in SEEN[0]["messages"]], ["user"])

    def test_pdf_rejected(self):
        put("d.pdf", b"%PDF-1.7")
        code, err = chat(files=["d.pdf"])
        self.assertEqual(code, 400)
        self.assertIn("d.pdf", err["error"])

    def test_errors(self):
        ev = chat(model="gemini:quota-flash")[1]
        self.assertIn("額度", [e for e in ev if e["type"] == "stderr"][0]["text"])
        self.assertEqual(ev[-1]["code"], 1)
        self.assertEqual(chat(model="gemini:../x")[0], 400)
        os.remove(providers.KEY_FILE)
        self.assertIn("還沒有設定", [e for e in chat()[1] if e["type"] == "stderr"][0]["text"])

    def test_stop(self):
        out = []
        t = threading.Thread(target=lambda: out.append(chat(model="gemini:slow-flash", run_id="r1")))
        t0 = time.time()
        t.start()
        while "r1" not in server.RUNS and time.time() - t0 < 5:
            time.sleep(0.02)
        self.assertTrue(json.loads(call("/api/stop", {"run_id": "r1"})[1])["ok"])
        t.join(5)
        self.assertLess(time.time() - t0, 5)
        self.assertEqual(out[0][1][-1]["code"], -1)
        self.assertEqual(server.RUNS, {})


if __name__ == "__main__":
    unittest.main()
