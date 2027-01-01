"""Two planted tests, never invoked as a fallback."""

from datetime import date, timedelta


def sample():
    out = []
    for d in range(10):
        frames = []
        for i in range(36):
            group = 1 if i % 2 == 0 else -1
            y = 0 if i == 0 else (-group if d < 5 else group)
            frames.append(
                dict(
                    t=34500 + 30 * i,
                    rows={"A": [2, 0, y, 0, 0, group, 0, 0, 0, 0, 0, 0, 1]},
                )
            )
        out.append(
            dict(
                date=(date(2000, 1, 1) + timedelta(days=d)).strftime("%Y%m%d"),
                eligible=True,
                frames=frames,
            )
        )
    return out


def fixture(role, msg):
    if role == "mine":
        return dict(
            action="freeze", extra=[], reason="Exercise a binary indicator only."
        )
    rule = dict(
        scope="*",
        event=[["trade30", 0, ">", 0]],
        control=[["trade30", 0, "<", 0]],
        match=[],
        outcome="up",
        horizon=1,
    )
    c = dict(
        claim="Planted fixture",
        evidence=[1, 2],
        test="Compare next synthetic frame.",
        falsifier="No lift.",
        alternative="Construction.",
        rule=rule,
    )
    return dict(note="Synthetic, deterministic.", cards=[c] if msg["last"] else [])
