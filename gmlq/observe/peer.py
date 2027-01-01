"""Synchronous, explicit transports for an operator's own model."""

import http.client
from ipaddress import ip_address
import json
from math import isfinite
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile
import time
from urllib.parse import urlsplit

from .._common import canonical, check, digest

_LIMIT = 1_048_576


def _unique(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs), "duplicate JSON key")
    return result


def _object(raw):
    try:
        obj = json.loads(raw, object_pairs_hook=_unique)
        # Also rejects non-finite numbers (including exponent overflow) and lone surrogates.
        canonical(obj)
    except (ValueError, RecursionError):
        raise ValueError("invalid or ambiguous JSON") from None
    check(type(obj) is dict, "expected JSON object")
    return obj


def _read(path, limit):
    # Require ordinary files in a trusted, private directory.
    check(stat.S_ISREG(path.lstat().st_mode), "expected regular mailbox file")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        check(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "unexpected file type")
        data = stream.read(limit + 1)
    check(len(data) <= limit, "mailbox file too large")
    return data


def _publish(path, data):
    # Publish only complete bytes. A concurrent writer can win, never be replaced.
    tmp = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        try:
            os.link(tmp.name, path)
        except FileExistsError:
            check(_read(path, len(data)) == data, "existing request differs")
    finally:
        Path(tmp.name).unlink(missing_ok=True)


class _Mailbox:
    def __init__(self, root, timeout):
        check(root is not None and str(root).strip(), "mailbox directory required")
        self.root = Path(root)
        self.timeout = timeout

    def __call__(self, role, request):
        _validate(role, request)
        packet = dict(role=role, request=request)
        ident = digest(packet)
        directory = self.root / role
        check(
            not self.root.is_symlink() and not directory.is_symlink(), "linked mailbox"
        )
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory.mkdir(mode=0o700, exist_ok=True)
        _publish(
            directory / (ident + ".request.json"),
            canonical(dict(packet, request_id=ident)),
        )
        answer = directory / (ident + ".response.json")
        end = time.monotonic() + self.timeout
        while True:
            try:
                data = _read(answer, _LIMIT)
                break
            except FileNotFoundError:
                left = end - time.monotonic()
                if left <= 0:
                    raise TimeoutError(f"missing {role} response for {ident}") from None
                time.sleep(min(left, 0.1))
        envelope = _object(data.decode("utf-8"))
        check(
            set(envelope) == {"request_id", "response"}
            and envelope["request_id"] == ident,
            "mismatched response envelope",
        )
        check(type(envelope["response"]) is dict, "expected response object")
        return envelope["response"]


def _endpoint(raw):
    try:
        url = urlsplit(raw)
        host, port = url.hostname, url.port
    except ValueError:
        raise ValueError("invalid GML_CHAT_URL") from None
    check(
        host
        and port != 0
        and url.username is None
        and not url.query
        and not url.fragment
        and all(32 < ord(c) < 127 for c in raw)
        and "\\" not in raw
        and url.path.rstrip("/").endswith("/chat/completions"),
        "invalid GML_CHAT_URL",
    )
    try:
        local = ip_address(host).is_loopback
    except ValueError:
        local = host == "localhost"
    check(
        url.scheme == "https" or (local and url.scheme == "http"),
        "GML_CHAT_URL requires HTTPS outside loopback",
    )
    return url, local


class _Chat:
    def __init__(self, timeout):
        self.url, local = _endpoint(os.getenv("GML_CHAT_URL", ""))
        self.model = os.getenv("GML_MODEL", "").strip()
        self._key = os.getenv("GML_CHAT_KEY", "")
        check(self.model, "GML_MODEL required")
        check(
            (local or self._key) and all(32 < ord(c) < 127 for c in self._key),
            "missing or invalid GML_CHAT_KEY",
        )
        self.timeout = timeout

    def _post(self, body):
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = "Bearer " + self._key
        # Direct connection. No proxy variables, redirects, retries or response logging.
        cls = (
            http.client.HTTPSConnection
            if self.url.scheme == "https"
            else http.client.HTTPConnection
        )
        conn = cls(self.url.hostname, self.url.port, timeout=self.timeout)
        try:
            conn.request("POST", self.url.path, body, headers)
            with conn.getresponse() as reply:
                if reply.status != 200:
                    raise RuntimeError(f"chat HTTP status {reply.status}")
                data = reply.read(_LIMIT + 1)
        except TimeoutError:
            raise TimeoutError("chat timed out") from None
        except (OSError, http.client.HTTPException, ValueError):
            raise RuntimeError("chat transport failed") from None
        finally:
            conn.close()
        check(len(data) <= _LIMIT, "chat reply too large")
        return _object(data.decode("utf-8"))

    def __call__(self, role, request):
        _validate(role, request)
        instruction = request.get("instruction")
        check(
            isinstance(instruction, str) and instruction.strip(), "instruction required"
        )
        payload = {k: v for k, v in request.items() if k != "instruction"}
        messages = [
            dict(
                role="system",
                content=f"{role}\n{instruction}\nReturn one JSON object only.",
            ),
            dict(role="user", content=canonical(payload).decode("utf-8")),
        ]
        envelope = self._post(canonical(dict(model=self.model, messages=messages)))
        try:
            choices = envelope["choices"]
            check(
                type(choices) is list and len(choices) == 1, "expected one chat choice"
            )
            content = choices[0]["message"]["content"]
        except (KeyError, TypeError):
            raise ValueError("malformed chat response") from None
        check(type(content) is str, "expected chat text")
        response = _object(content)
        check(
            not self._key or canonical(self._key)[1:-1] not in canonical(response),
            "chat response contains credential",
        )
        return response


def _validate(role, request):
    check(role in ("observe", "mine"), "unknown peer role")
    check(type(request) is dict, "request must be an object")


def make_peer(kind, *, mailbox=None, timeout=300):
    """Return peer(role, request) -> dict. No automatic substitute on failure."""
    check(
        type(timeout) in (int, float) and isfinite(timeout) and timeout > 0,
        "positive finite timeout required",
    )
    if kind == "mailbox":
        return _Mailbox(mailbox, timeout)
    if kind == "chat":
        return _Chat(timeout)
    raise ValueError("unknown peer kind")
