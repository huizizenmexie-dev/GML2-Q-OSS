"""Closed rule vocabulary and descriptive, equally weighted daily contrasts."""

from collections import Counter, defaultdict
from datetime import date
from fractions import Fraction
import operator

FIELDS = (
    "spread",
    "stale",
    "r30",
    "r300",
    "prev",
    "trade30",
    "trade300",
    "add30",
    "depth3",
    "depth10",
    "dbid",
    "dask",
    "volume",
)
_INDEX = {name: i for i, name in enumerate(FIELDS)}
_MOVE = _INDEX["r30"]
_OPS = {
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    ">": operator.gt,
    "<=": operator.le,
    ">=": operator.ge,
    "abs==": lambda x, y: abs(x) == y,
}
_REASONS = (
    "ineligible",
    "outside_session",
    "history",
    "cross_session",
    "discontinuous",
    "missing",
    "overlap",
    "neither",
    "immature",
    "unmatched",
)


def _symbol(s):
    return type(s) is str and len(s) == 1 and "A" <= s <= "Z"


def check_rule(rule):
    """Accept only plain JSON data. No model-provided expressions or callbacks."""
    if type(rule) is not dict or set(rule) != {
        "event",
        "control",
        "scope",
        "match",
        "outcome",
        "horizon",
    }:
        raise ValueError(
            "expected exactly scope, event, control, match, outcome, horizon"
        )
    if type(rule["scope"]) is not str or (
        rule["scope"] != "*" and not _symbol(rule["scope"])
    ):
        raise ValueError("scope must be * or A-Z")
    if type(rule["outcome"]) is not str or rule["outcome"] not in (
        "opposite",
        "same",
        "up",
        "down",
        "flat",
    ):
        raise ValueError("invalid outcome")
    if type(rule["horizon"]) is not int or not 1 <= rule["horizon"] <= 6:
        raise ValueError("horizon must be an integer in 1..6")
    match = rule["match"]
    if (
        type(match) is not list
        or len(match) > len(FIELDS)
        or any(type(f) is not str or f not in FIELDS for f in match)
        or len(set(match)) != len(match)
    ):
        raise ValueError("match must be a list of distinct fields")
    for group in ("event", "control"):
        terms = rule[group]
        if type(terms) is not list or not 1 <= len(terms) <= 32:
            raise ValueError(f"{group} requires 1..32 comparisons")
        for term in terms:
            if type(term) is not list or len(term) != 4:
                raise ValueError("expected [field, lag, op, integer]")
            field, lag, op, value = term
            if (
                type(field) is not str
                or field not in FIELDS
                or type(lag) is not int
                or not 0 <= lag <= 6
                or type(op) is not str
                or op not in _OPS
                or type(value) is not int
            ):
                raise ValueError(f"invalid comparison in {group}")


def _validate_day(day, seen):
    if type(day) is not dict or type(day.get("eligible")) is not bool:
        raise ValueError("each day requires a boolean eligible")
    stamp = day.get("date")
    if (
        type(stamp) is not str
        or len(stamp) != 8
        or not stamp.isascii()
        or not stamp.isdigit()
        or stamp in seen
    ):
        raise ValueError("expected distinct YYYYMMDD dates")
    date.fromisoformat(stamp)
    seen.add(stamp)
    if type(day.get("frames")) is not list:
        raise ValueError("frames must be a list")
    previous = -1
    symbols = set()
    for frame in day["frames"]:
        if type(frame) is not dict or type(frame.get("rows")) is not dict:
            raise ValueError("each frame requires a rows object")
        t = frame.get("t")
        if type(t) is not int or not previous < t < 86400:
            raise ValueError("expected increasing seconds within a day")
        previous = t
        for symbol, row in frame["rows"].items():
            if (
                not _symbol(symbol)
                or type(row) is not list
                or len(row) not in (0, len(FIELDS))
                or any(x is not None and type(x) is not int for x in row)
            ):
                raise ValueError("expected a symbol and 13 integer/null values or []")
            symbols.add(symbol)
    return sorted(symbols)


def _session(t):
    if 34200 <= t <= 41400:
        return 1
    if 46800 <= t <= 54000:
        return 2
    return 0


def _window_error(frames, symbol, first, last, session):
    for j in range(first, last + 1):
        frame = frames[j]
        if _session(frame["t"]) != session:
            return "cross_session"
        if j > first and frame["t"] - frames[j - 1]["t"] != 30:
            return "discontinuous"
        if not frame["rows"].get(symbol):
            return "missing"
    return None


def _hit(outcome, current, future):
    if outcome == "same":
        return current * future > 0
    if outcome == "opposite":
        return current * future < 0
    if outcome == "flat":
        return future == 0
    return future > 0 if outcome == "up" else future < 0


def _samples(rule, frames, symbols, excluded):
    terms = [
        [(_INDEX[f], lag, _OPS[op], v) for f, lag, op, v in rule[group]]
        for group in ("event", "control")
    ]
    lookback = max(lag for group in terms for _, lag, _, _ in group)
    match = [_INDEX[f] for f in rule["match"]]
    relative = rule["outcome"] in ("same", "opposite")
    for symbol in symbols:
        for i, frame in enumerate(frames):
            session = _session(frame["t"])
            if not session:
                excluded["outside_session"] += 1
                continue
            if i < lookback:
                excluded["history"] += 1
                continue
            error = _window_error(frames, symbol, i - lookback, i, session)
            if error:
                excluded[error] += 1
                continue
            row = frame["rows"][symbol]
            key = tuple(row[k] for k in match)
            # Inspect both predicates in full before classifying either side.
            checks = [
                [(frames[i - lag]["rows"][symbol][k], op, v) for k, lag, op, v in group]
                for group in terms
            ]
            if (
                None in key
                or (relative and row[_MOVE] is None)
                or any(x is None for group in checks for x, _, _ in group)
            ):
                excluded["missing"] += 1
                continue
            event, control = (all(op(x, v) for x, op, v in group) for group in checks)
            if event == control:
                excluded["overlap" if event else "neither"] += 1
                continue
            end = i + rule["horizon"]
            if end >= len(frames):
                excluded["immature"] += 1
                continue
            error = _window_error(frames, symbol, i, end, session)
            if error:
                excluded[error] += 1
                continue
            future = frames[end]["rows"][symbol][_MOVE]
            if future is None:
                excluded["missing"] += 1
                continue
            yield symbol, key, event, _hit(rule["outcome"], row[_MOVE], future)


def _mean(values):
    return sum(values, Fraction()) / len(values)


def _daily(rule, day, symbols):
    excluded = Counter(dict.fromkeys(_REASONS, 0))
    frames = day["frames"]
    result = dict(
        date=day["date"],
        eligible=day["eligible"],
        events=0,
        event_hits=0,
        controls=0,
        control_hits=0,
        pairs=0,
        effect=None,
        excluded=dict(excluded),
    )
    if not day["eligible"]:
        result["excluded"]["ineligible"] = len(symbols) * len(frames)
        return result, None

    cells = defaultdict(Counter)
    for symbol, key, event, hit in _samples(rule, frames, symbols, excluded):
        counts = cells[symbol, key]
        counts["events" if event else "controls"] += 1
        counts["event_hits" if event else "control_hits"] += int(hit)

    effects = defaultdict(list)
    for (symbol, _), counts in cells.items():
        n, m = counts["events"], counts["controls"]
        if not n or not m:
            excluded["unmatched"] += n + m
            continue
        result["pairs"] += min(n, m)
        for field, number in counts.items():
            result[field] += number
        effects[symbol].append(
            Fraction(counts["event_hits"], n) - Fraction(counts["control_hits"], m)
        )
    result["excluded"] = dict(excluded)
    contrast = _mean([_mean(group) for group in effects.values()]) if effects else None
    if contrast is not None:
        result["effect"] = float(contrast)
    return result, contrast


def evaluate(rule, days, min_pairs=5, min_days=2):
    """Return descriptive screening results, preserving days without matched data."""
    check_rule(rule)
    if type(days) is not list or any(
        type(n) is not int or n < 1 for n in (min_pairs, min_days)
    ):
        raise ValueError("expected a list of days and positive integer thresholds")
    seen, daily, effects = set(), [], []
    excluded = Counter(dict.fromkeys(_REASONS, 0))
    for day in days:
        symbols = _validate_day(day, seen)
        if rule["scope"] != "*":
            symbols = [rule["scope"]]
        result, contrast = _daily(rule, day, symbols)
        daily.append(result)
        excluded.update(result["excluded"])
        if contrast is not None:
            effects.append(contrast)
    pairs = sum(d["pairs"] for d in daily)
    positive = sum(x > 0 for x in effects)
    effect = _mean(effects) if effects else None
    if len(effects) < min_days or pairs < min_pairs:
        status = "INSUFFICIENT"
    elif effect > 0 and positive * 2 > len(effects):
        status = "PASS"
    else:
        status = "FAIL"
    return dict(
        status=status,
        effect=float(effect) if effect is not None else None,
        pairs=pairs,
        paired_days=len(effects),
        positive_days=positive,
        days=daily,
        excluded=dict(excluded),
    )
