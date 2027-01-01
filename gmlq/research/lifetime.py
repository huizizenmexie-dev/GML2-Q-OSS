"""Descriptive session-age profiles for one frozen rule on one replay path."""

from statistics import mean


def _index(days: list[dict]) -> dict[int, dict]:
    by_age = {}
    for row in days:
        if not isinstance(row, dict) or not {"age", "n", "gain"} <= row.keys():
            raise ValueError("expected age, n and gain on every session")
        age, n, gain = row["age"], row["n"], row["gain"]
        if type(age) is not int or age < 1 or age in by_age:
            raise ValueError("session ages must be unique positive integers")
        if type(n) is not int or n < 0:
            raise ValueError("paired count must be a nonnegative integer")
        if n == 0:
            if gain is not None:
                raise ValueError("a session with no scored pairs has no gain")
        elif type(gain) not in (int, float) or not -1 <= gain <= 1:
            raise ValueError("expected a finite paired Brier gain in [-1, 1]")
        by_age[age] = row
    return by_age


def _pattern(early, day5, late, followup, delta):
    """Names describe the observed windows only, never a fitted time to expiry."""
    if None in (early, day5, late):
        return "insufficient"
    if early <= delta:
        return "no_early_gain"
    # A single noisy day is not enough to call persistent underperformance.
    if late < -delta:
        return "below_baseline"
    if late > delta:
        return "sustained" if day5 > delta else "late_gain"
    if followup is not None and followup > delta:
        return "recurrent_gain"
    return "faded_by_day5" if day5 <= delta else "later_fade"


def summarize(days: list[dict], *, delta: float, width: int = 5,
              delays: tuple = (0, 1, 3, 5, 10, 20)) -> dict:
    """Compare equal-day windows following a fixed origin, excluding the origin.

    Each row supplies age (one-based session), n (paired forecasts scored),
    and gain (daily mean baseline Brier loss minus rule loss). Keep the same
    eligibility policy and rule version across rows. Other keys such as phase
    are metadata. A delay d scores ages d+1 through d+width. Days with no
    scored pairs and absent sessions leave holes, never a zero or a shorter
    mean. The named windows do not depend on the delay grid or width.
    """
    if type(delta) not in (int, float) or not 0 < delta <= 1:
        raise ValueError("delta must be a fixed gain threshold in (0, 1]")
    if type(width) is not int or width < 1:
        raise ValueError("width must be a positive integer")
    if not isinstance(delays, (tuple, list)) or any(
        type(d) is not int or d < 0 for d in delays
    ):
        raise ValueError("delays must be nonnegative integers")

    indexed = _index(days)
    scored = {age: r for age, r in indexed.items() if r["n"]}

    def window(start: int, end: int) -> dict:
        rows = [r for age, r in scored.items() if start <= age <= end]
        full = len(rows) == end - start + 1
        return {
            "delay": start - 1, "start": start, "end": end,
            "status": "complete" if full else "partial" if rows else "unavailable",
            "days": len(rows), "n": sum(r["n"] for r in rows),
            "mean_gain": mean(r["gain"] for r in rows) if full else None,
        }

    named = {"early": window(1, 3), "day5": window(5, 5),
             "late": window(6, 10), "followup": window(11, 20)}
    early, day5, late, followup = (item["mean_gain"] for item in named.values())
    pattern = _pattern(early, day5, late, followup, delta)
    if indexed and not scored:
        pattern = "no_pairs"
    return {
        "windows": [window(d + 1, d + width) for d in delays],
        **named,
        "early_minus_late": early - late if None not in (early, late) else None,
        "missing_pairs_ages": sorted(indexed.keys() - scored.keys()),
        "pattern": pattern,
        "delta": delta,
        "limitations": [
            "One path, overlapping windows, descriptive contrasts only.",
            "No scored pairs may reflect no eligible events or missing labels.",
            "Worse Brier scores alone do not show an inverted direction.",
            "Returning gain does not identify recurrence of a market state.",
            "Threshold crossings do not establish expiry, equivalence or causality.",
        ],
    }
