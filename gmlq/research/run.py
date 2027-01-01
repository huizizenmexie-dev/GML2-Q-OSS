"""Write-once research bundles. Replay recorded decisions without re-calling peers."""
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import csv
import json
import tempfile
from statistics import mean

from .._common import canonical, check, digest
from .agents import Local, Mailbox, write_packet
from .engine import Design, experiment, utc
from .report import render

FILES = ("knowledge.jsonl", "ledger.jsonl", "outcomes.jsonl", "summary.json", "days.csv", "report.html")


def _hashes(root):
    return {k: sha256((root / k).read_bytes()).hexdigest() for k in FILES}


def _days(path, cards):
    with path.open("x", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["id", "series", "day", "age", "phase", "plan", "n", "gain",
                         "directional_n", "agreement", "abstain", "no_start", "no_end"])
        for c in cards:
            for key in ("shadow", "frozen", "final"):
                for row in c[key]:
                    writer.writerow([c["id"], key, *(row[k] for k in
                                    ("day", "age", "phase", "plan", "n", "gain", "directional_n", "agreement")),
                                     *(row["reasons"].get(k, 0)
                                       for k in ("ABSTAIN", "NO_START", "NO_END"))])


def knowledge(result):
    """Research notes for review after unsealing. No auto-promotion or feedback."""
    for c in result["cards"]:
        groups = {}
        for row in c["shadow"]:
            groups.setdefault(row["phase"], []).append(row)
        by_state = {}
        for phase, rows in sorted(groups.items()):
            values = [r["gain"] for r in rows if r["n"]]
            by_state[phase] = dict(sessions=len(rows), scored=len(values),
                                   n=sum(r["n"] for r in rows), planned=sum(r["plan"] for r in rows),
                                   conditional_gain=mean(values) if values else None)
        yield dict(synthetic_only=True, review_required=True, by_state=by_state,
                   seed=result["seed"], scenario=result["scenario"], design=result["design_hash"],
                   pattern=c["lifetime"]["pattern"], factor=c.get("factor"),
                   validation=c["validation"]["status"], **{k: c[k] for k in
                   ("id", "claim", "mechanism", "falsifier", "rule", "pin", "status", "clocks")})


def _write(design, root, peer, clock):
    previous, seq = None, 0
    with (root / "ledger.jsonl").open("xb") as log:
        def emit(kind, **payload):
            nonlocal previous, seq
            seq += 1
            body = dict(seq=seq, prev=previous, kind=kind, **payload)
            previous = digest(body)
            log.write(canonical(dict(body, hash=previous)) + b"\n")
            log.flush()

        def release(rows):
            with (root / "outcomes.jsonl").open("xb") as f:
                for row in rows:
                    f.write(canonical(row) + b"\n")

        result = experiment(design, peer, emit=emit, release=release, clock=clock)
    write_packet(root / "summary.json", result)
    with (root / "knowledge.jsonl").open("xb") as out:
        for entry in knowledge(result):
            out.write(canonical(entry) + b"\n")
    _days(root / "days.csv", result["cards"])
    (root / "report.html").write_bytes(render(result).encode("utf-8"))
    write_packet(root / "manifest.json", dict(last=previous, events=seq, files=_hashes(root)))
    return result


def run(design, output, *, exchange=None, timeout=300):
    """Never overwrite a trial, including a failed or interrupted one."""
    check(bool(design.roles) == (exchange is not None), "exchange and roles must agree")
    check(type(timeout) is int and 1 <= timeout <= 86400, "timeout must be 1 to 86400 seconds")
    root = Path(output)
    if exchange is not None:
        a, b = root.resolve(), Path(exchange).resolve()
        check(not (a.is_relative_to(b) or b.is_relative_to(a)), "use separate directories")
    root.mkdir(parents=True, exist_ok=False)
    peer = None
    try:
        peer = Mailbox(exchange, design.roles, timeout) if exchange is not None else Local()
        return _write(design, root, peer, utc)
    except (Exception, KeyboardInterrupt) as exc:
        write_packet(root / "incomplete.json", {"status": "incomplete", "type": type(exc).__name__})
        raise
    finally:
        if isinstance(peer, Mailbox):
            peer.close()


def verify(directory):
    """Recompute predictions, decisions, scores and report on the same runtime.

    The manifest detects drift, not a malicious reissuance of an entire run.
    To anchor a record, keep the manifest independently.
    """
    root = Path(directory)
    check(not (root / "incomplete.json").exists(), "incomplete trial")
    manifest = json.loads((root / "manifest.json").read_bytes())
    check(manifest["files"] == _hashes(root), "changed run file")
    with (root / "ledger.jsonl").open("rb") as f:
        records = [json.loads(line) for line in f]
    check(records and records[0]["kind"] == "design", "missing plan")
    raw = records[0]["plan"]
    design = Design(**(raw | {"roles": tuple(raw["roles"])}))
    replies = iter(r for r in records if r["kind"] == "exchange")
    stamps = iter(r["at"]["utc"] for r in records if r["kind"] in ("T0", "T1", "T2", "T3"))
    local = Local()

    def clock():
        value = next(stamps, None)
        check(isinstance(value, str) and datetime.fromisoformat(value).tzinfo is not None,
              "missing timestamp or time zone")
        return value

    def recorded(role, request):
        row = next(replies, None)
        check(row and role == row["role"] and digest(request) == digest(row["request"]),
              "different request on replay")
        if role not in design.roles:
            check(digest(local(role, request)) == digest(row["response"]), "offline peer mismatch")
        return row["response"]

    with tempfile.TemporaryDirectory() as tmp:
        result = _write(design, Path(tmp), recorded, clock)
        regenerated = json.loads((Path(tmp) / "manifest.json").read_bytes())
        check(manifest == regenerated, "replay mismatch")
    return result
