import json
import os
import shutil
import subprocess
import tempfile
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch, Mock

import test_gemini as base
import server


class StorageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        config = patch.multiple(server, HISTORY=tmp.name, ASSISTANT_FILE=str(self.root / "as" / "data.json"))
        config.start()
        self.addCleanup(config.stop)

    def request(self, method, body=None, suffix=""):
        req = urllib.request.Request(base.GUI + "/api/chats/chat" + suffix,
                                     data=json.dumps(body).encode() if body is not None else None, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_corrupt_meta(self):
        path = self.root / "chat.json"
        for bad in (b"{", b"[]", b"{}"):
            path.write_bytes(bad)
            self.assertEqual(self.request("POST", {"title":"new"}, "/meta")[0], 500)
            self.assertEqual(self.request("GET")[0], 500)
            self.assertEqual(path.read_bytes(), bad)

    def test_revisions(self):
        data = {"messages":[{"text":"hello"}]}
        self.assertEqual(self.request("PUT", data)[1]["revision"], 1)
        self.assertEqual(self.request("PUT", data)[0], 409)
        self.assertEqual(self.request("POST", {"title":"new","revision":1}, "/meta")[1]["revision"], 2)
        self.assertEqual(server.list_chats()[0]["revision"], 2)
        self.assertEqual(self.request("PUT", dict(data, revision=1))[0], 409)
        self.assertEqual(self.request("GET")[1]["messages"], data["messages"])
        self.assertEqual(self.request("DELETE", suffix="?revision=1")[0], 409)
        self.assertEqual(self.request("DELETE", suffix="?revision=2")[0], 200)
        self.assertEqual(self.request("PUT", dict(data, revision=2))[0], 409)

    def test_image_compaction(self):
        block = {"type":"image", "source":{"type":"base64", "media_type":"image/png", "data":"QUJD"*200}}
        msg = {"parts":[{"result":[block, block]}], "live":True}
        path = self.root / "chat.json"
        with patch.multiple(server, MAX_BODY=2200, UPLOADS=str(self.root)):
            self.assertEqual(self.request("PUT", {"messages":[msg]})[0], 200)
            self.assertTrue(self.request("GET")[1]["messages"][0]["live"])
            self.assertFalse((self.root / "backups").exists())
            msg["live"] = False
            data = {"revision":1, "messages":[msg]}
            path.write_text(json.dumps(data), encoding="utf8")
            raw = path.read_bytes()
            with patch.object(server, "write_blob", side_effect=OSError("disk full")):
                self.assertEqual(self.request("GET")[1], data)
                self.assertEqual(path.read_bytes(), raw)
            chat = self.request("GET")[1]
            self.assertEqual(chat["revision"], 2)
            self.assertNotIn("QUJD", json.dumps(chat))
            self.assertEqual(self.request("GET")[1], chat)
            self.assertEqual([p.read_bytes() for p in self.root.glob("backups/*.json")], [raw])
            self.assertEqual([p.read_bytes() for p in self.root.glob("tool-*")], [b"ABC"*200])
            self.assertEqual(self.request("PUT", data)[0], 409)
            data["revision"] = 2
            self.assertEqual(len(self.request("PUT", data)[1]["images"]), 2)

    def test_too_large(self):
        old = {"messages": [{"role": "assistant", "parts": [{"kind": "tool", "result": [
            {"type": "image", "source": {"type": "base64", "data": "QUJD"}}]}]}]}
        self.assertEqual(self.request("PUT", old)[0], 200)
        with patch.multiple(server, MAX_BODY=2 << 20, MAX_DRAIN=10 << 20):
            code, res = self.request("PUT", {"messages": [{"text": "x" * (3 << 20)}], "revision": 1})
        self.assertEqual(code, 413)
        self.assertIn("對話太大，無法儲存", res["error"])
        self.assertEqual(self.request("GET")[1]["messages"], old["messages"])   # 沒有被覆寫，舊圖片也還在
        self.assertEqual(self.request("PUT", dict(old, revision=1))[0], 200)
        self.assertEqual(self.request("GET")[1]["messages"], old["messages"])   # 重新儲存也不會動到舊圖片

    def test_pick(self):
        self.request("PUT", {"messages": [{"text": "a"}], "title": "t"})
        pick = {"lead": "gpt", "leadModel": "gpt:gpt-6.1", "model": "opus"}
        self.assertEqual(self.request("POST", {"pick": dict(pick, other="x"), "revision": 1}, "/meta")[0], 200)
        chat = self.request("GET")[1]
        self.assertEqual((chat["pick"], chat["title"], chat["messages"]), (pick, "t", [{"text": "a"}]))
        self.assertEqual(self.request("POST", {"title": "n", "revision": 2}, "/meta")[0], 200)
        self.assertEqual(self.request("GET")[1]["pick"], pick)          # 改名稱不影響選擇
        for bad in ("gpt", {"lead": 1}):
            self.assertEqual(self.request("POST", {"pick": bad, "revision": 3}, "/meta")[0], 400)

    def test_legacy(self):
        (self.root / "chat.json").write_text('{"messages":[]}')
        self.assertEqual(self.request("GET")[1]["revision"], 0)
        self.assertEqual(self.request("PUT", {"messages":[]})[0], 409)
        self.assertEqual(self.request("PUT", {"messages":[], "revision":0})[0], 200)

    def test_assistant_permissions(self):
        read = "mcp__demo__search"
        for t in (read, "WebFetch", "Bash", "mcp__demo__delete"):
            self.assertEqual(base.call("/api/assistant", {"allowed_tools":[t]})[0], 400)
        with patch.object(server, "ASSISTANT_READONLY", {read}):
            self.assertEqual(base.call("/api/assistant", {"allowed_tools":[read]})[0], 200)
        self.assertEqual(server.update_assistant(prompt="new")["allowed_tools"], [])
        self.assertEqual(server.assistant_data()["allowed_tools"], [read])

    def test_cache(self):
        server.update_assistant(prompt="a")
        server.update_assistant(last={"text":"old","at":1})
        self.assertIsNone(server.update_assistant(prompt="b")["last"])
        with server.ASSISTANT_BUSY:
            self.assertEqual(base.call("/api/chat", {"mode":"assistant"})[0], 409)
            self.assertEqual(base.call("/api/assistant", {"prompt":"c"})[0], 409)
        h = Mock()
        with patch.object(server, "update_assistant", side_effect=OSError("disk")):
            server.Handler._assistant_emit(h, {"type":"claude","data":{"type":"result","result":"new"}})
        self.assertTrue(h._sse.call_args[0][0]["data"]["is_error"])

    def test_assistant_run(self):
        server.update_assistant(prompt="weather")
        def fake(emit, group, cmd, *args):
            self.cmd = cmd
            emit({"type":"claude","data":{"type":"result","result":"summary"}})
            return 0
        with patch.object(server, "CLAUDE", "fake"), patch.object(server.Handler, "_claude_run", staticmethod(fake)):
            self.assertEqual(base.call("/api/chat", {"mode":"assistant","permission_mode":"bypassPermissions"})[0], 200)
        self.assertIn("dontAsk", self.cmd)
        self.assertIn("--strict-mcp-config", self.cmd)
        self.assertNotIn("bypassPermissions", self.cmd)
        self.assertEqual(server.load_assistant()["last"]["text"], "summary")

    def test_runs_and_validation(self):
        for body in ({"mode":"unknown"}, [], {"run_id":[]}, {"message":1}, {"files":"x"}, {"cwd":1}):
            self.assertEqual(base.call("/api/chat", body)[0], 400)
        group = server.RunGroup()
        with patch.dict(server.RUNS, {"duplicate":group}):
            self.assertEqual(base.call("/api/chat", {"run_id":"duplicate"})[0], 409)
            self.assertIs(server.RUNS["duplicate"], group)
            base.call("/api/stop", {"run_id":"duplicate"})
            self.assertTrue(group.stopped)
        self.assertEqual(base.call("/api/chat", {"run_id":"invalid"})[0], 400)
        self.assertNotIn("invalid", server.RUNS)

    @unittest.skipUnless(os.name == "nt", "Windows package")
    def test_pack(self):
        shutil.copy(Path(server.BASE) / "pack.ps1", self.root)
        (self.root / "workspace").mkdir()
        (self.root / "workspace" / "private.txt").write_text("private")
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "pack.ps1"],
                       cwd=self.root, check=True, stdout=subprocess.PIPE)
        with zipfile.ZipFile(next((self.root / "dist").glob("*.zip"))) as z:
            self.assertEqual(z.namelist(), ["claude_gui/pack.ps1"])
