"""Command-line entry points for the offline prototype."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

from .agents import Local, read_packet, write_packet
from .cohort import cohort
from .engine import Design
from .run import run, verify
from .synthetic import SCENARIOS


def _peer(folder, timeout):
    """Protocol test for a fresh, trusted mailbox, never an external API client."""
    local = Local()
    limit = time.monotonic() + timeout
    while not (folder / "closed.json").exists():
        if time.monotonic() > limit:
            raise TimeoutError("no new request")
        for role in ("astra", "grokbot"):
            for src in sorted((folder / role).glob("*.request.json")):
                dst = src.with_name(src.name.replace(".request.", ".response."))
                if not dst.exists():
                    packet = read_packet(src)
                    reply = local(role, packet["request"])
                    write_packet(dst, dict(request_id=packet["request_id"], response=reply))
                    limit = time.monotonic() + timeout
        time.sleep(.05)


def main():
    parser = argparse.ArgumentParser(prog="python -m gmlq.research")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="start one new synthetic trial")
    p.add_argument("--scenario", choices=SCENARIOS, default="burst")
    p.add_argument("--days", type=int, default=33)
    p.add_argument("--seed", type=int, default=17)
    p.add_argument("--mine-lag", type=int, default=1, help="sessions between T1 and T2")
    p.add_argument("--delivery-lag", type=int, default=1, help="sessions between T2 and T3")
    p.add_argument("--delta", type=float, default=.012)
    p.add_argument("--out", type=Path, help="new output directory, default runs/<UTC time>")
    p.add_argument("--exchange", type=Path, help="new, separate file mailbox")
    p.add_argument("--role", choices=["astra", "grokbot", "both"], help="external role(s)")
    p.add_argument("--timeout", type=int, default=300, help="seconds per file response")
    sub.add_parser("verify", help="reproduce one sealed trial").add_argument("directory", type=Path)
    c = sub.add_parser("cohort", help="combine complete trial bundles for one prespecified card")
    c.add_argument("directories", type=Path, nargs="+")
    c.add_argument("--card", default="H1")
    c.add_argument("--independent", action="store_true", help="declare independent fixed paths")
    s = sub.add_parser("peer", help="offline file-exchange smoke test, no model")
    s.add_argument("directory", type=Path)
    s.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args(sys.argv[1:] or ["run"])
    if args.cmd == "peer":
        _peer(args.directory, args.timeout)
        return
    if args.cmd == "verify":
        result = verify(args.directory)
        print("Reproduced:", args.directory, result["design_hash"])
        return
    if args.cmd == "cohort":
        out = cohort([verify(d) for d in args.directories], args.card, independent=args.independent)
        print(json.dumps(out, indent=2, allow_nan=False))
        return
    if args.role and not args.exchange:
        parser.error("--role requires --exchange")
    roles = () if not args.exchange else (
        ("astra", "grokbot") if args.role in (None, "both") else (args.role,))
    design = Design(scenario=args.scenario, days=args.days, seed=args.seed, mine_lag=args.mine_lag,
                    delivery_lag=args.delivery_lag, delta=args.delta, roles=roles)
    where = args.out or Path("runs") / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    print("Synthetic only |", design.scenario, "| external roles:", roles or "none")
    summary = run(design, where, exchange=args.exchange, timeout=args.timeout)
    for c in summary["cards"]:
        print(c["id"], c["status"], c["lifetime"]["pattern"])
    print((where / "report.html").resolve())


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"Stopped: {exc}")
