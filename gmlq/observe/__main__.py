"""Command line entry for research tasks and read-only replay verification."""

from pathlib import Path
import argparse, sys, json, os, tempfile
from .loop import run, need, read, write
from .peer import make_peer
from .demo import sample, fixture


def load(folder):
    paths = sorted(Path(folder).glob("????????.json"))
    need(paths, "no daily files")
    days = []
    for p in paths:
        d = read(p)
        need(d["date"] == p.stem, "file date mismatch")
        days.append(d)
    return days


def main():
    cli = argparse.ArgumentParser(prog="python -m gmlq.observe")
    sub = cli.add_subparsers(dest="cmd", required=True)
    prepare = sub.add_parser(
        "sample", help="write 10 artificial days for model integration tests"
    )
    prepare.add_argument("--out", required=True, type=Path)
    opts = dict(
        rounds=1,
        discovery=1,
        validation=2,
        holdout=2,
        segment=54,
        limit=1000,
        min_pairs=5,
        min_days=2,
    )
    for mode in ("demo", "run", "verify"):
        p = sub.add_parser(mode)
        p.add_argument("--out", required=True, type=Path)
        if mode != "demo":
            p.add_argument("--input", type=Path)
        if mode == "run":
            p.add_argument("--peer", choices=["chat", "mailbox"], required=True)
            p.add_argument("--mailbox", type=Path)
            p.add_argument("--timeout", type=int, default=300)
            for k, value in opts.items():
                p.add_argument("--" + k.replace("_", "-"), type=int, default=value)
    a = cli.parse_args()
    if a.cmd == "sample":
        a.out.mkdir(mode=0o700, parents=True, exist_ok=False)
        for day in sample():
            write(a.out / (day["date"] + ".json"), day)
        print("10 synthetic dates, 36 frames per date. Do not mix with real data.")
        return
    if a.cmd == "demo":
        result = run(sample(), a.out, fixture, rounds=2, identity="synthetic-fixture")
    elif a.cmd == "run":
        need(a.input is not None, "--input daily directory required")
        need(a.peer != "mailbox" or a.mailbox is not None, "--mailbox required")
        peer = make_peer(a.peer, mailbox=a.mailbox, timeout=a.timeout)
        ident = (
            "chat/" + os.environ.get("GML_MODEL", "") if a.peer == "chat" else "mailbox"
        )
        result = run(
            load(a.input), a.out, peer, identity=ident, **{k: vars(a)[k] for k in opts}
        )
    else:
        m = read(a.out / "manifest.json")
        need(
            a.input is not None or m["identity"] == "synthetic-fixture",
            "--input required",
        )
        days = sample() if m["identity"] == "synthetic-fixture" else load(a.input)
        # Verification only works on a temporary copy.
        from shutil import copyfile

        with tempfile.TemporaryDirectory() as tmp:
            q = Path(tmp)
            for path in a.out.glob("*.json"):
                need(not path.is_symlink(), "symlink")
                copyfile(path, q / path.name)
            before = set(q.glob("*.json"))
            result = run(days, q, None, identity=m["identity"], **m["options"])
            need(before == set(q.glob("*.json")), "missing record")
            exp = {"manifest.json", "report.json"}
            for seq in range(1, len(result["rounds"]) + 1):
                exp.update(
                    f"round-{seq:03d}.{name}.json"
                    for name in ("frozen", "selection", "result")
                )
            exp.update("q%06d.json" % j for j in range(1, result["requests"] + 1))
            need({p.name for p in before} == exp, "unexpected records")
    print(
        json.dumps(
            dict(
                requests=result["requests"],
                rounds=[
                    [x["status"] for x in r["decisions"]] for r in result["rounds"]
                ],
                seal=result["end"],
                excluded=result["excluded"],
            )
        )
    )


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        print(
            "STOP:",
            (
                str(exc)[:180]
                if isinstance(exc, (ValueError, RuntimeError, TimeoutError))
                else type(exc).__name__
            ),
            file=sys.stderr,
        )
        sys.exit(2)
