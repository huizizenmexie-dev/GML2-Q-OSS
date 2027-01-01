"""Mailbox helper to be run by a trusted grokBot service outside the controller."""

from pathlib import Path
from .._common import check, canonical, digest
from .peer import _read, _object, _publish, _LIMIT
from .loop import observation, factor_rule
import re
import time


def respond_once(mailbox, role, model):
    """Process at most one outstanding request with model(role, request) -> dict."""
    check(role in ("observe", "mine"), "unknown role")
    directory = Path(mailbox) / role
    check(
        not Path(mailbox).is_symlink() and not directory.is_symlink(), "linked mailbox"
    )
    for path in sorted(directory.glob("*.request.json")):
        check(re.fullmatch(r"[0-9a-f]{64}\.request\.json", path.name), "request name")
        key = path.name.split(".")[0]
        reply = directory / (key + ".response.json")
        check(not reply.is_symlink(), "linked response")
        if reply.exists():
            continue
        packet = _object(_read(path, _LIMIT).decode("utf-8"))
        check(
            set(packet) == {"role", "request_id", "request"}
            and packet["role"] == role
            and key
            == packet["request_id"]
            == digest(dict(role=role, request=packet["request"])),
            "request mismatch",
        )
        r = packet["request"]
        check(
            isinstance(r, dict) and isinstance(r.get("instruction"), str),
            "malformed task",
        )
        v = model(role, _object(canonical(r).decode("utf-8")))
        if role == "observe":
            observation(v, r["frame"], r["last"])
        else:
            factor_rule(r["card"]["rule"], v)
        data = canonical(dict(request_id=key, response=v))
        check(len(data) <= _LIMIT, "response too large")
        _publish(reply, data)
        return True
    return False


def serve(mailbox, role, model, *, limit, idle_seconds=600):
    """One serial worker per role. Exit at a finite count or on idle timeout."""
    check(
        type(limit) is int
        and limit > 0
        and type(idle_seconds) is int
        and idle_seconds > 0,
        "invalid budget",
    )
    count = 0
    end = time.monotonic() + idle_seconds
    while count < limit and time.monotonic() < end:
        if respond_once(mailbox, role, model):
            count += 1
            end = time.monotonic() + idle_seconds
        else:
            time.sleep(0.2)
    return count
