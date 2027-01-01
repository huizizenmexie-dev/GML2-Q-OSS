"""Project three authorized local Parquet streams into anonymous observation days.

The daily eligibility decision is retrospective. Never expose it or the full
output file to a blind observer. See docs/FEED.zh-CN.md for the input contract.
"""

import argparse
from bisect import bisect_left
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
from string import ascii_uppercase
from tempfile import NamedTemporaryFile

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

TIMES = (*range(34500, 41101, 30), *range(47100, 53401, 30))
MS = np.array(TIMES, dtype=np.int64) * 1000
CLOSE = 54_300_000
BASE = "date time ex_code wind_code price volume".split()
DEPTH = [
    f"{side}_{field}{i}"
    for side in ("bid", "ask")
    for field in ("px", "vol")
    for i in range(1, 11)
]
EXTRA = {
    "quotes": ["prev_close", "num_trades", "cum_volume", "cum_amount", *DEPTH],
    "trades": ["trade_code", "bs_flag"],
    "orders": ["order_type", "order_code"],
}


class Invalid(ValueError):
    """Only fixed, non-identifying reason codes may enter a daily report."""


def require(condition, reason):
    if not condition:
        raise Invalid(reason)


def unique(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result), "duplicate_key")
    return result


def settings(path):
    cfg = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    require(
        isinstance(cfg, dict)
        and set(cfg) <= {"watch", "qa", "days", "min_minutes", "exclude"},
        "settings",
    )
    watch, qa = cfg.get("watch"), cfg.setdefault("qa", [])
    require(
        isinstance(watch, list)
        and 1 <= len(watch) <= len(ascii_uppercase)
        and isinstance(qa, list),
        "size",
    )
    codes = watch + qa
    require(
        all(isinstance(c, str) and re.fullmatch(r"[15][A-Z0-9]{5}", c) for c in codes)
        and len(set(codes)) == len(codes),
        "symbols",
    )
    minimum = cfg.setdefault("min_minutes", 190)
    require(type(minimum) is int and 1 <= minimum <= 237, "min_minutes")
    days = cfg.get("days")
    require(isinstance(days, dict) and days, "days")
    for day, streams in days.items():
        require(re.fullmatch(r"[0-9]{8}", day), "day")
        date.fromisoformat(day)
        require(isinstance(streams, dict) and streams.keys() == EXTRA.keys(), "streams")
        for item in streams.values():
            require(
                isinstance(item, dict)
                and item.keys() == {"path", "sha256"}
                and isinstance(item["path"], str)
                and item["path"]
                and isinstance(item["sha256"], str)
                and re.fullmatch("[a-f0-9]{64}", item["sha256"]),
                "manifest",
            )
    excluded = cfg.setdefault("exclude", [])
    require(
        isinstance(excluded, list)
        and all(isinstance(s, str) and s in days for s in excluded),
        "exclude",
    )
    return cfg


def numbers(table, key):
    col = table[key]
    require(
        not col.null_count
        and (pa.types.is_integer(col.type) or pa.types.is_floating(col.type)),
        "number_type",
    )
    raw = col.to_numpy()
    require(((raw >= 0) & (raw < 2**53)).all(), "number_domain")
    values = raw.astype(np.int64, copy=False)
    require(np.array_equal(values, raw), "fractional")
    return values


def match(table, column, value):
    data = table[column]
    if pa.types.is_null(data.type):
        return np.zeros(len(table), dtype=bool)
    return pc.fill_null(pc.equal(data, value), False).to_numpy()


def decode_clock(t, compact):
    if compact:
        require(((t >= 60000) & (t < 190000)).all(), "mixed_units")
        t = t * 1000
    require(((t >= 60000000) & (t < 190000000) & (t % 10 == 0)).all(), "clock_grid")
    minute, second = t // 100000 % 100, t // 1000 % 100
    require(((minute < 60) & (second < 60)).all(), "clock")
    return t // 10000000 * 3600000 + minute * 60000 + second * 1000 + t % 1000


def groups(reader, codes):
    """Skip only row groups provably disjoint from the requested codes."""
    index = reader.schema.names.index("ex_code")
    for i in range(reader.num_row_groups):
        stats = reader.metadata.row_group(i).column(index).statistics
        if stats and stats.has_min_max and isinstance(stats.min, str):
            if not any(stats.min <= c <= stats.max for c in codes):
                continue
        yield i


def load(root, item, name, day, codes, quality, compact=False):
    fields = BASE + EXTRA[name]
    if compact and name == "trades":
        fields += ["ask_order_id", "bid_order_id"]
    pieces = []
    path = root / item["path"]
    require(path.is_file(), "file")
    with path.open("rb") as handle:
        # A whole-file hash requires reading all bytes even when most row
        # groups can be excluded from decoding. Use the same open file.
        require(
            hashlib.file_digest(handle, "sha256").hexdigest() == item["sha256"],
            "checksum",
        )
        handle.seek(0)
        reader = pq.ParquetFile(handle)
        require(set(fields) <= set(reader.schema_arrow.names), "columns")
        selected = list(groups(reader, codes))
        for batch in reader.iter_batches(
            columns=fields, row_groups=selected, use_threads=False
        ):
            subset = batch.filter(
                pc.is_in(batch.column("ex_code"), value_set=pa.array(codes))
            )
            if subset.num_rows:
                pieces.append(subset)
    require(pieces, "empty_stream")
    table = pa.Table.from_batches(pieces)
    require((numbers(table, "date") == int(day)).all(), "wrong_day")
    if name == "quotes":
        compact = bool((numbers(table, "time") < 1000000).any())
    streams = {}
    for code in codes:
        part = table.filter(pc.equal(table["ex_code"], code))
        require(len(part), "missing_symbol")
        sh = code.startswith("5")
        wind = part["wind_code"]
        require(
            not wind.null_count and pc.all(pc.starts_with(wind, code)).as_py(),
            "identity",
        )
        expected = code + (".SH" if sh else ".SZ")
        quality["suffix_conflicts"] += int((~match(part, "wind_code", expected)).sum())
        stamps = decode_clock(
            numbers(part, "time"), compact and sh and name == "quotes"
        )
        if (np.diff(stamps) < 0).any():
            order = np.argsort(stamps, kind="stable")
            stamps, part = stamps[order], part.take(order)
        streams[code] = stamps, part
    return streams, compact


def events(stream, trades, sh, compact, quality):
    times, data = stream
    volume, price = numbers(data, "volume"), numbers(data, "price")
    field = "bs_flag" if trades else "order_code"
    side = match(data, field, "B").astype(np.int8) - match(data, field, "S")
    kind = "trade_code" if trades else "order_type"
    blank = (volume == 0) & (price == 0)
    ignored = blank & match(data, kind, " ")
    if trades:
        if compact and sh:
            require(data[kind].null_count == len(data), "compact_type")
            printed = (
                (side != 0)
                & (numbers(data, "bid_order_id") > 0)
                & (numbers(data, "ask_order_id") > 0)
            )
        else:
            printed = match(data, kind, "\x00" if sh else "0")
        active = printed & (volume > 0) & (price > 0)
        if not sh:
            ignored |= (volume > 0) & match(data, kind, "C")
        quality["unsided"] += int((active & (side == 0)).sum())
    else:
        valid = (volume > 0) & (side != 0)
        added = ("A",) if sh else ("0", "1", "2", "U")
        active = valid & np.logical_or.reduce([match(data, kind, k) for k in added])
        if sh:
            ignored |= (match(data, kind, "D") & valid) | (
                match(data, kind, "S") & blank
            )
    # Any unclassified message makes this symbol fail its daily audit.
    clean = bool((active | ignored).all())
    weights = volume[active] if trades else np.ones(active.sum(), dtype=np.int64)
    require(int(weights.max(initial=0)) * len(weights) < 2**63, "volume_overflow")
    return times[active], weights, side[active], price[active], clean


def windows(event, seconds):
    times, weights, sides, _, _ = event
    left = times.searchsorted(MS - seconds * 1000)
    right = times.searchsorted(MS - 10, side="right")

    def totals(values):
        sums = np.concatenate(([0], values.cumsum(dtype=np.int64)))
        return sums[right] - sums[left]

    return totals(weights * sides), totals(weights)


def books(stamps, data, quality):
    valid = ((stamps >= 34200000) & (stamps < 41400000)) | (
        (stamps >= 46800000) & (stamps < 53820000)
    )
    same = np.diff(stamps) == 0
    changed = np.zeros_like(same)
    levels = {}
    for side, direction in (("bid", -1), ("ask", 1)):
        previous = None
        depth = np.zeros_like(stamps)
        for i in range(1, 11):
            px = numbers(data, f"{side}_px{i}")
            qty = numbers(data, f"{side}_vol{i}")
            changed |= (np.diff(px) != 0) | (np.diff(qty) != 0)
            valid &= (px % 10 == 0) & ((px == 0) == (qty == 0))
            if previous is None:
                valid &= px > 0
                levels[side] = px
            else:
                valid &= (px == 0) | (
                    (previous > 0) & ((px - previous) * direction > 0)
                )
            previous = px
            depth = depth + qty
            if i in (3, 10):
                levels[side + str(i)] = depth
    valid &= levels["bid"] < levels["ask"]
    for key in ("num_trades", "cum_volume", "cum_amount", "prev_close", "price"):
        levels[key] = numbers(data, key)
        changed |= np.diff(levels[key]) != 0
    conflicts = np.unique(stamps[1:][same & changed])
    quality["conflicting_stamps"] += int(len(conflicts))
    valid &= ~np.isin(stamps, conflicts)
    return valid, levels, conflicts


def reconciled(stamps, levels, conflicts, prints):
    closing = int(stamps.searchsorted(CLOSE)) - 1
    if closing < 0 or stamps[closing] < 53820000 or stamps[closing] in conflicts:
        return False
    price = int(levels["price"][closing])
    ts, size, _, px, _ = prints
    count = int(ts.searchsorted(CLOSE))
    volume = int(size[:count].sum())
    require(volume * int(px[:count].max(initial=0)) < 2**63, "amount_overflow")
    amount = int(px[:count] @ size[:count])
    return (
        price > 0
        and price % 10 == 0
        and count == levels["num_trades"][closing]
        and volume == levels["cum_volume"][closing]
        and abs(amount - 10000 * int(levels["cum_amount"][closing])) <= 10000
    )


def signed(value, edges, start=0):
    if value == 0:
        return 0
    magnitude = start + bisect_left(edges, abs(value))
    return magnitude if value > 0 else -magnitude


def move(mid, base):
    if not base:
        return None
    return signed(round((mid - base) * 10000 / base), (3, 10, 30, 100), 1)


def pressure(delta, total):
    return signed(round(10 * delta / total), (1, 4, 7)) if total else 0


def project(stamps, valid, book, prints, adds):
    short, long, notices = windows(prints, 30), windows(prints, 300), windows(adds, 30)

    def visible(at):
        # Never skip past a newer invalid snapshot to rescue an older one.
        pos = int(stamps.searchsorted(at - 1000, side="right")) - 1
        if pos < 0 or not valid[pos] or at - stamps[pos] > 6000:
            return None
        return pos

    def midpoint2(pos):
        return (
            int(book["bid"][pos]) + int(book["ask"][pos]) if pos is not None else None
        )

    for j, end in enumerate(MS):
        now = visible(end)
        if now is None:
            yield []
            continue
        prev = visible(end - 30000)
        mid = midpoint2(now)
        width = int(book["ask"][now] - book["bid"][now])
        diff = round(width * 20000 / mid, 1)
        row = [
            1 + bisect_left((2, 5, 10, 20), diff),
            int(end - stamps[now] > 4000),
            move(mid, midpoint2(prev)),
            move(mid, midpoint2(visible(end - 300000))),
            move(mid, 2 * int(book["prev_close"][now])),
        ]
        for net, total in (short, long, notices):
            row.append(pressure(int(net[j]), int(total[j])))
        for count in ("3", "10"):
            buy, sell = int(book["bid" + count][now]), int(book["ask" + count][now])
            row.append(pressure(buy - sell, buy + sell))
        for side in ("bid3", "ask3"):
            current = int(book[side][now])
            before = current if prev is None else int(book[side][prev])
            row.append(pressure(current - before, current + before))
        ratio = round(100 * int(short[1][j]) / int(long[1][j])) if long[1][j] else 0
        yield row + [bisect_left((2, 7, 13, 20), ratio)]


def daily(root, cfg, day):
    quality = dict(
        qa_failed=0,
        watch_failed=0,
        suffix_conflicts=0,
        conflicting_stamps=0,
        unsided=0,
        low_coverage=0,
        unknown_messages=0,
        failed_reconciliation=0,
    )
    output = dict(date=day, eligible=False, quality=quality, frames=[])
    if day in cfg["exclude"]:
        quality["error"] = "excluded"
        return output
    watch = cfg["watch"]
    codes = watch + cfg["qa"]
    frames = [dict(t=t, rows={}) for t in TIMES]
    try:
        sources = cfg["days"][day]

        def read(name, short=False):
            return load(root, sources[name], name, day, codes, quality, short)

        quotes, compact = read("quotes")
        trades, _ = read("trades", compact)
        orders, _ = read("orders")
        for index, code in enumerate(codes):
            stamps, data = quotes[code]
            valid, book, conflicts = books(stamps, data, quality)
            prints = events(trades[code], True, code.startswith("5"), compact, quality)
            adds = events(orders[code], False, code.startswith("5"), compact, quality)
            covered = len(np.unique(stamps[valid] // 60000))
            low = covered < cfg["min_minutes"]
            unknown = not (prints[-1] and adds[-1])
            mismatch = not reconciled(stamps, book, conflicts, prints)
            quality["low_coverage"] += int(low)
            quality["unknown_messages"] += int(unknown)
            quality["failed_reconciliation"] += int(mismatch)
            if low or unknown or mismatch:
                quality["watch_failed" if code in watch else "qa_failed"] += 1
            elif code in watch:
                rows = project(stamps, valid, book, prints, adds)
                for frame, row in zip(frames, rows, strict=True):
                    frame["rows"][ascii_uppercase[index]] = row
    except Invalid as exc:
        quality["error"] = str(exc)
    except (OSError, pa.ArrowException, ValueError, TypeError, KeyError, OverflowError):
        quality["error"] = "unreadable_input"
    else:
        if not quality["watch_failed"]:
            output.update(eligible=True, frames=frames)
    return output


def run(config, out):
    config, out = Path(config), Path(out)
    cfg = settings(config)
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    if out.is_symlink() or any(out.iterdir()):
        raise FileExistsError("choose an empty output directory")
    accepted = 0
    for day in sorted(cfg["days"]):
        result = daily(config.parent, cfg, day)
        # Keep an incomplete day invisible and never overwrite another run.
        handle = NamedTemporaryFile(dir=out, mode="w", encoding="utf-8", delete=False)
        try:
            with handle:
                json.dump(result, handle, separators=(",", ":"), allow_nan=False)
                handle.flush()
                os.fsync(handle.fileno())
            os.link(handle.name, out / f"{day}.json")
        finally:
            Path(handle.name).unlink(missing_ok=True)
        accepted += result["eligible"]
    return accepted, len(cfg["days"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        accepted, total = run(args.config, args.out)
    except (OSError, ValueError, TypeError):
        parser.error("invalid private manifest or output directory")
    print(f"Eligible days: {accepted}/{total}")
    return 0 if accepted == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
