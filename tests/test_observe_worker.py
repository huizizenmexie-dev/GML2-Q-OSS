import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from gmlq.observe.worker import serve, respond_once
from gmlq.observe.peer import make_peer
from gmlq.observe.demo import fixture, sample
from gmlq.observe.loop import run
from gmlq._common import canonical


class WorkerTests(unittest.TestCase):
    def test_native_model_loop(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            box = root / "mail"
            peer = make_peer("mailbox", mailbox=box, timeout=4)
            days = sample()[:5]
            days[0]["frames"] = days[0]["frames"][:3]
            with ThreadPoolExecutor(2) as pool:
                tasks = [
                    pool.submit(serve, box, role, fixture, limit=n, idle_seconds=8)
                    for role, n in [("observe", 3), ("mine", 1)]
                ]
                report = run(days, root / "run", peer)
                self.assertEqual([t.result() for t in tasks], [3, 1])
            self.assertEqual(
                report["rounds"][0]["decisions"][0]["status"], "HOLDOUT_PASS"
            )
            self.assertFalse(respond_once(box, "mine", self.fail))
            self.assertEqual(run(days, root / "run", None), report)

    def test_bad_request_never_sent_to_model(self):
        with TemporaryDirectory() as tmp:
            role = Path(tmp) / "observe"
            role.mkdir()
            key = "0" * 64
            (role / (key + ".request.json")).write_bytes(
                canonical(
                    dict(
                        role="observe",
                        request_id=key,
                        request={"instruction": "sample"},
                    )
                )
            )
            with self.assertRaises(ValueError):
                respond_once(tmp, "observe", self.fail)


class ChatIntegration(unittest.TestCase):
    def test_serial_http_headers_and_replay(self):
        import os, json, threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from unittest.mock import patch

        roles = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                sys_msg, user = body["messages"]
                role = sys_msg["content"].splitlines()[0]
                roles.append(role)
                model_output = fixture(role, json.loads(user["content"]))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(
                    canonical(
                        {
                            "choices": [
                                {"message": {"content": json.dumps(model_output)}}
                            ]
                        }
                    )
                )

        with TemporaryDirectory() as tmp, HTTPServer(
            ("127.0.0.1", 0), Handler
        ) as server:
            worker = threading.Thread(
                target=server.serve_forever, args=(0.01,), daemon=True
            )
            worker.start()
            try:
                with patch.dict(
                    os.environ,
                    GML_CHAT_URL=f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
                    GML_CHAT_KEY="",
                    GML_MODEL="fixture",
                ):
                    days = sample()
                    out = Path(tmp) / "journal"
                    result = run(days, out, make_peer("chat", timeout=3), rounds=2)
                    self.assertEqual(
                        roles, ["observe"] * 36 + ["mine"] + ["observe"] * 36
                    )
                    self.assertEqual(run(days, out, None, rounds=2), result)
                    self.assertEqual(len(roles), 73)
            finally:
                server.shutdown()
                worker.join()
