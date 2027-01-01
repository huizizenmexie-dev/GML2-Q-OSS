"""No provider, credentials, external network or model required."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from unittest.mock import patch

from gmlq._common import canonical, digest
from gmlq.observe.peer import make_peer

REQUEST = {"instruction": "只返回对象", "items": [{"a": 1, "b": 2}]}


class MailboxTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.peer = make_peer("mailbox", mailbox=self.root, timeout=0.005)
        self.ident = digest(dict(role="observe", request=REQUEST))
        self.outgoing = self.root / "observe" / (self.ident + ".request.json")
        self.incoming = self.root / "observe" / (self.ident + ".response.json")

    def publish(self):
        with self.assertRaises(TimeoutError):
            self.peer("observe", REQUEST)
        self.assertEqual(
            json.loads(self.outgoing.read_bytes()),
            dict(role="observe", request_id=self.ident, request=REQUEST),
        )

    def test_late_response_and_restart(self):
        self.publish()
        before = self.outgoing.stat()
        self.incoming.write_bytes(
            canonical(dict(request_id=self.ident, response={"ok": True}))
        )
        retry = make_peer("mailbox", mailbox=self.root, timeout=0.01)
        self.assertEqual(
            retry(
                "observe",
                {"items": [{"b": 2, "a": 1}], "instruction": REQUEST["instruction"]},
            ),
            {"ok": True},
        )
        after = self.outgoing.stat()
        self.assertEqual(
            (before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns)
        )
        self.assertEqual(len(list(self.outgoing.parent.iterdir())), 2)
        with self.assertRaises(TimeoutError):
            retry("mine", REQUEST)
        self.assertFalse((self.root / "mine" / self.outgoing.name).exists())
        self.assertEqual(len(list((self.root / "mine").glob("*.request.json"))), 1)

    def test_conflict_never_overwrites(self):
        self.publish()
        self.outgoing.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.peer("observe", REQUEST)
        self.assertEqual(self.outgoing.read_bytes(), b"{}")

    def test_live_publish_and_atomic_reply(self):
        peer = make_peer("mailbox", mailbox=self.root, timeout=2)
        with ThreadPoolExecutor(max_workers=2) as workers:
            waiting = [workers.submit(peer, "observe", REQUEST) for _ in range(2)]
            end = time.monotonic() + 1
            while not self.outgoing.exists() and time.monotonic() < end:
                time.sleep(0.005)
            self.assertEqual(json.loads(self.outgoing.read_bytes())["request"], REQUEST)
            tmp = self.incoming.with_suffix(".tmp")
            tmp.write_bytes(
                canonical(dict(request_id=self.ident, response={"ok": True}))
            )
            tmp.rename(self.incoming)
            for result in waiting:
                self.assertEqual(result.result(), {"ok": True})
        self.assertEqual(len(list(self.outgoing.parent.iterdir())), 2)

    def test_bad_envelopes(self):
        self.publish()
        for raw in (
            '{"request_id":"wrong","response":{}}',
            '{"request_id":"ID","response":{},"extra":true}',
            '{"request_id":"ID","response":null}',
            '{"request_id":"ID","response":{},"response":{}}',
            '{"request_id":"ID","response":{"a":1,"a":2}}',
            '{"request_id":"ID","response":{"n":NaN}}',
            '{"request_id":"ID","response":{"n":1e999}}',
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.incoming.write_text(
                    raw.replace("ID", self.ident), encoding="utf-8"
                )
                self.peer("observe", REQUEST)

    def test_reject_link_and_oversize(self):
        self.publish()
        target = self.root / "other"
        target.write_bytes(canonical(dict(request_id=self.ident, response={})))
        self.incoming.symlink_to(target)
        with self.assertRaises(ValueError):
            self.peer("observe", REQUEST)
        self.incoming.unlink()
        self.incoming.write_bytes(target.read_bytes() + b" " * 1_048_576)
        with self.assertRaises(ValueError):
            self.peer("observe", REQUEST)

    def test_invalid_inputs_do_not_publish(self):
        for role, request in (
            ("../mine", {}),
            ("mine", []),
            ("observe", {"n": float("inf")}),
        ):
            with self.assertRaises(ValueError):
                self.peer(role, request)
        self.assertFalse(list(self.root.rglob("*.json")))
        for timeout in (-1, 0, True, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                make_peer("mailbox", mailbox=self.root, timeout=timeout)
        with self.assertRaises(ValueError):
            make_peer("mailbox")
        with self.assertRaises(ValueError):
            make_peer("unknown")


class FakeChat(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        server = self.server
        body = self.rfile.read(int(self.headers["Content-Length"]))
        server.calls.append(
            (self.path, self.headers.get("Authorization"), json.loads(body))
        )
        self.send_response(server.status, "synthetic-secret")
        if server.status == 302:
            self.send_header("Location", server.redirect)
        self.end_headers()
        self.wfile.write(server.body)


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), FakeChat)
        self.addCleanup(self.http.server_close)
        self.http.calls = []
        self.http.status = 200
        self.http.redirect = f"http://localhost:{self.http.server_port}/elsewhere"
        self.set_reply('{"ok":true}')
        worker = Thread(target=self.http.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.http.shutdown)
        env = patch.dict(
            os.environ,
            {
                "GML_CHAT_URL": f"http://127.0.0.1:{self.http.server_port}/v1/chat/completions",
                "GML_MODEL": "test-model",
            },
            clear=True,
        )
        env.start()
        self.addCleanup(env.stop)

    def set_reply(self, content):
        self.http.body = canonical({"choices": [{"message": {"content": content}}]})

    def test_local_no_key_and_authenticated_calls(self):
        for role, auth in (("observe", None), ("mine", "Bearer synthetic-secret")):
            if auth:
                os.environ["GML_CHAT_KEY"] = "synthetic-secret"
            peer = make_peer("chat", timeout=2)
            self.assertEqual(peer(role, REQUEST), {"ok": True})
            path, header, body = self.http.calls[-1]
            self.assertEqual((path, header), ("/v1/chat/completions", auth))
            self.assertEqual(body["model"], "test-model")
            self.assertNotIn("synthetic-secret", str(body) + repr(peer))
            self.assertIn(REQUEST["instruction"], body["messages"][0]["content"])
            self.assertIn(role, str(body["messages"]))
            self.assertIn('"a":1', body["messages"][-1]["content"])

    def test_no_redirect_or_fallback(self):
        os.environ["GML_CHAT_KEY"] = "synthetic-secret"
        for status in (302, 401, 500):
            self.http.status = status
            with self.assertRaises(RuntimeError) as caught:
                make_peer("chat", timeout=2)("observe", REQUEST)
            self.assertNotIn("synthetic-secret", str(caught.exception))
        self.assertEqual(len(self.http.calls), 3)

    def test_service_cannot_return_key_to_caller(self):
        os.environ["GML_CHAT_KEY"] = "synthetic-secret"
        self.set_reply('{"note":"synthetic-secret"}')
        with self.assertRaises(ValueError) as caught:
            make_peer("chat", timeout=2)("mine", REQUEST)
        self.assertNotIn("synthetic-secret", str(caught.exception))

    def test_malformed_content_is_rejected(self):
        peer = make_peer("chat", timeout=2)
        for content in (
            "[]",
            "NaN",
            "text {}",
            '{"a":1,"a":2}',
            '{"a":1e999}',
            '{"a":Infinity}',
            None,
        ):
            self.set_reply(content)
            with self.subTest(content=content), self.assertRaises(ValueError):
                peer("mine", REQUEST)
        self.http.body = b'{"choices":[],"choices":[{"message":{"content":"{}"}}]}'
        with self.assertRaises(ValueError):
            peer("mine", REQUEST)

    def test_configuration_before_network(self):
        for url in (
            "",
            "http://example.invalid/v1/chat/completions",
            "http://127.0.0.1.example.invalid/chat/completions",
            "https://user:password@example.invalid/chat/completions",
            "https://example.invalid/chat/completions",  # key required
            "http://localhost:0/chat/completions",
            "http://localhost/",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                with patch.dict(os.environ, GML_CHAT_URL=url):
                    make_peer("chat")
        with patch.dict(os.environ, GML_MODEL=""):
            with self.assertRaises(ValueError):
                make_peer("chat")
        self.assertEqual(self.http.calls, [])
