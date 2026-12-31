"""手機連線的測試：憑證、配對、撤銷、權限限制。只綁本機位址，不開放區網、不改防火牆。

  python tests/test_remote.py
"""
import http.client
import json
import os
import ssl
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_gemini as base  # noqa: E402
import qr  # noqa: E402
import remote  # noqa: E402
import server  # noqa: E402

LOCAL = "127.0.0.1"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


@unittest.skipUnless(os.name == "nt", "憑證目前只支援 Windows")
class RemoteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = os.path.join(cls.tmp.name, "remote")
        cls.patches = [patch.object(server, "HISTORY", cls.tmp.name), patch.object(remote, "local_ips", lambda: [LOCAL]),
                       patch.object(remote, "PRIVATE", remote.PRIVATE + [remote.ipaddress.ip_network("127.0.0.0/8")]),
                       patch.dict(server.CONFIG, {"token": "main-secret", "cwd": cls.tmp.name})]
        for p in cls.patches:
            p.start()
        server.REMOTE.folder, server.REMOTE.port = cls.folder, 0
        server.remote_start(LOCAL)
        cls.ctx = ssl.create_default_context(cadata=server.REMOTE.ca())

    @classmethod
    def tearDownClass(cls):
        server.REMOTE.stop()
        for p in cls.patches:
            p.stop()
        cls.tmp.cleanup()

    def http(self, method, path, body=None, cookie=None, headers=None, raw=False, timeout=10):
        c = http.client.HTTPSConnection(LOCAL, server.REMOTE.port, context=self.ctx, timeout=timeout)
        h = dict(headers or {})
        if cookie:
            h["Cookie"] = "cg_device=" + cookie
        c.request(method, path, None if body is None else json.dumps(body), h)
        r = c.getresponse()
        if raw:
            return r
        data = r.read()
        c.close()
        try:
            return r.status, json.loads(data.decode("utf-8")), r
        except ValueError:
            return r.status, data, r

    def pair(self):
        code = server.REMOTE.new_code()
        status, _, r = self.http("POST", "/api/pair", {"code": code[:4] + "-" + code[4:].lower()}, headers={"User-Agent": "Mozilla (iPhone)"})
        self.assertEqual(status, 200)
        cookie = r.getheader("Set-Cookie")
        for flag in ("Secure", "HttpOnly", "SameSite=Strict"):
            self.assertIn(flag, cookie)
        return cookie.split(";")[0].split("=", 1)[1]

    def local(self, path, body=None):
        """電腦瀏覽器對 4041 的請求 (需要主密碼)"""
        req = base.urllib.request.Request(base.GUI + path, data=None if body is None else json.dumps(body).encode(),
                                          headers={"X-Token": "main-secret"})
        try:
            with base.urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except base.urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    @staticmethod
    def run_body(**kw):
        return dict({"run_id": "r" + os.urandom(4).hex(), "chat_id": "c" + os.urandom(4).hex(),
                     "chat": {"title": "t", "cwd": "C:/Windows"}, "user": {"text": "hi"},
                     "mode": "claude", "message": "hi", "cwd": "C:/Windows"}, **kw)

    def test_certificate(self):
        pem = os.path.join(self.folder, "server.pem")
        before, ca = read(pem), server.REMOTE.ca()
        self.assertEqual(remote.make_certificate(self.folder, LOCAL), pem)
        self.assertEqual(read(pem), before)                 # 還有效就沿用
        with tempfile.TemporaryDirectory() as d:
            for n in os.listdir(self.folder):
                with open(os.path.join(self.folder, n), "rb") as a, open(os.path.join(d, n), "wb") as b:
                    b.write(a.read())
            remote.make_certificate(d, "192.168.77.1")      # 換 IP：重簽伺服器憑證，CA 不變
            self.assertNotEqual(read(os.path.join(d, "server.pem")), before)
            self.assertEqual(remote.Remote(d).ca(), ca)
        with self.assertRaises(ssl.SSLError):               # 沒安裝憑證的裝置連不上
            http.client.HTTPSConnection(LOCAL, server.REMOTE.port, timeout=5).request("GET", "/")
        c = http.client.HTTPConnection(LOCAL, server.REMOTE.port, timeout=5)
        with self.assertRaises((OSError, http.client.HTTPException)):   # 不提供明文 HTTP
            c.request("GET", "/")
            c.getresponse()

    def test_pages_public_api_closed(self):
        for p in ("/", "/manifest.webmanifest", "/sw.js", "/icon-180.png"):
            self.assertEqual(self.http("GET", p)[0], 200, p)
        self.assertNotIn(b"main-secret", self.http("GET", "/")[1])
        for h, q in (({}, ""), ({"X-Token": "main-secret"}, ""), ({}, "?token=main-secret"), ({"X-Forwarded-For": LOCAL}, "")):
            status, data, _ = self.http("GET", "/api/config" + q, headers=h)
            self.assertEqual((status, data.get("pair")), (401, True))
        self.assertEqual(self.http("POST", "/api/runs", self.run_body())[0], 401)
        self.assertEqual(self.http("DELETE", "/api/chats/x?revision=1")[0], 401)

    def test_pairing(self):
        status, res = self.local("/api/remote", {"action": "pair"})
        self.assertEqual((status, res["qr"][:4]), (200, "<svg"))
        code, wrong = res["code"], "2222222A"
        for _ in range(4):
            self.assertEqual(self.http("POST", "/api/pair", {"code": wrong})[0], 403)
        self.assertEqual(self.http("POST", "/api/pair", {"code": code})[0], 200)
        self.assertEqual(self.http("POST", "/api/pair", {"code": code})[0], 403)      # 只能用一次
        code = server.REMOTE.new_code()
        for _ in range(5):
            self.http("POST", "/api/pair", {"code": wrong})
        self.assertEqual(self.http("POST", "/api/pair", {"code": code})[0], 403)      # 錯 5 次作廢
        code = server.REMOTE.new_code()
        server.REMOTE.pair["until"] = 0
        self.assertEqual(self.http("POST", "/api/pair", {"code": code})[0], 403)      # 過期
        self.assertEqual(self.http("POST", "/api/pair", {"code": "x" * 2000})[0], 400)
        secret = self.pair().split(".")[1]
        self.assertNotIn(secret, read(os.path.join(self.folder, "devices.json")))     # 只存雜湊

    def test_route_whitelist(self):
        dev = self.pair()
        status, cfg, _ = self.http("GET", "/api/config", cookie=dev)
        self.assertEqual((status, cfg["remote"]), (200, True))
        for m, p in (("GET", "/api/remote"), ("GET", "/api/remote/ca.crt"), ("GET", "/api/plugins/list"), ("GET", "/api/nope"),
                     ("POST", "/api/remote"), ("POST", "/api/cwd"), ("POST", "/api/openai/key"), ("POST", "/api/openai/mode"),
                     ("POST", "/api/openai/login"), ("POST", "/api/gemini/key"), ("POST", "/api/assistant"),
                     ("POST", "/api/plugins/install"), ("POST", "/api/plugins/enable"), ("PUT", "/api/chats/abc"), ("DELETE", "/api/nope")):
            self.assertEqual(self.http(m, p, None if m == "GET" else {}, cookie=dev)[0], 403, (m, p))
        self.assertEqual(self.http("POST", "/api/stop", {"run_id": "x"}, cookie=dev, headers={"Origin": "https://evil.example"})[0], 403)

    def test_dangerous_runs_denied(self):
        dev = self.pair()
        bad = [{"mode": "shell", "message": "whoami"}, {"permission_mode": "bypassPermissions"},
               {"permissions": {"claude": "bypassPermissions"}}, {"permissions": {"claude": "default", "gpt": "bypassPermissions"}},
               {"mode": "graph", "permissions": {"gpt": "bypassPermissions"}},
               {"message": "/plugin install x@y"}, {"message": " /mcp add x -- calc.exe"}, {"message": "/mcp list", "model": "gpt:"}]
        with patch.object(server, "CLAUDE", "fake"), patch.object(server.subprocess, "Popen") as popen:
            for kw in bad:
                self.assertEqual(self.http("POST", "/api/runs", self.run_body(**kw), cookie=dev)[0], 403, kw)
                self.assertEqual(self.http("POST", "/api/chat", self.run_body(**kw), cookie=dev)[0], 400, kw)
                # 第二層：就算路由漏掉，執行入口也會擋下
                job = server.Job.__new__(server.Job)
                job.remote, job.log, job.reject = True, None, None
                job.chat(self.run_body(**kw))
                self.assertEqual(job.reject[0], 403, kw)
            popen.assert_not_called()

    def test_run_uses_safe_folder_and_mode(self):
        dev, seen = self.pair(), []

        def fake(emit, group, cmd, cwd, *a):
            seen.append((cmd, cwd))
            return 0
        with patch.object(server, "CLAUDE", "fake"), patch.object(server.Handler, "_claude_run", staticmethod(fake)):
            body = self.run_body()
            self.assertEqual(self.http("POST", "/api/runs", body, cookie=dev)[0], 202)
            for _ in range(200):
                if not server.CHAT_RUNS:
                    break
                time.sleep(0.02)
            cmd, cwd = seen[0]
            self.assertEqual(cwd, self.tmp.name)                                       # 不採用手機給的目錄
            self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "default")       # 不沿用電腦全域設定的模式
            url = "/api/chats/" + body["chat_id"]
            chat = self.http("GET", url, cookie=dev)[1]
            self.assertEqual(chat["cwd"], self.tmp.name)
            self.assertEqual(self.http("POST", url + "/meta", {"title": "新", "cwd": "C:/Windows", "revision": chat["revision"]}, cookie=dev)[0], 200)
            chat = self.http("GET", url, cookie=dev)[1]
            self.assertEqual((chat["title"], chat["cwd"]), ("新", self.tmp.name))
            server.change_chat(body["chat_id"], chat["revision"], {"cwd": "not-absolute"}, True)
            again = self.run_body(chat_id=body["chat_id"], revision=chat["revision"] + 1)
            self.assertEqual(self.http("POST", "/api/runs", again, cookie=dev)[0], 400)
            self.assertEqual(len(seen), 1)

    def test_revoke_closes_streams(self):
        dev = self.pair()
        r = self.http("GET", "/api/events", cookie=dev, raw=True)
        self.assertIn(b"changed", r.readline())
        done = threading.Event()
        threading.Thread(target=lambda: (r.read(), done.set()), daemon=True).start()
        self.assertEqual(self.local("/api/remote", {"action": "revoke", "id": dev.split(".")[0]})[0], 200)
        self.assertTrue(done.wait(3))
        self.assertEqual(self.http("GET", "/api/chats", cookie=dev)[0], 401)

    def test_stream_limit(self):
        dev = self.pair()
        opened = [self.http("GET", "/api/events", cookie=dev, raw=True) for _ in range(remote.MAX_STREAMS)]
        self.assertTrue(all(r.status == 200 for r in opened))
        self.assertEqual(self.http("GET", "/api/events", cookie=dev)[0], 429)
        server.REMOTE.revoke(dev.split(".")[0])

    def test_settings_only_from_this_computer(self):
        self.assertEqual(self.local("/api/remote")[1]["on"], True)
        with patch.object(server.Handler, "_is_local", return_value=False):
            self.assertEqual(self.local("/api/remote")[0], 403)
            self.assertEqual(self.local("/api/remote", {"action": "pair"})[0], 403)
        with self.assertRaises(remote.RemoteError):
            server.remote_start("0.0.0.0")

    def test_qr(self):
        for n, size in ((10, 21), (17, 21), (18, 25), (40, 29), (78, 33), (106, 37)):
            self.assertEqual({len(r) for r in qr.matrix("x" * n)}, {size})
        with self.assertRaises(ValueError):
            qr.matrix("x" * 107)


if __name__ == "__main__":
    unittest.main(verbosity=2)
