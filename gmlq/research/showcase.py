"""Build a standalone teaching replay from five complete, offline fixture runs."""
from html import escape
import argparse
import json
from pathlib import Path

from .._common import check
from .agents import Local
from .engine import Design, experiment
from .report import _article, _CSS, SCENARIOS as LABELS
from .synthetic import SCENARIOS


def build():
    panels, tabs, windows = [], [], []
    visible = []
    for idx, scenario in enumerate(SCENARIOS):
        trace = []

        def record(kind, **payload):
            if kind == "exchange" and payload["role"] == "astra":
                req = payload["request"]
                trace.append([req["day"], req["cut"], payload["response"]["note"],
                              [[r[k] for k in ("code", "mid_x2", "book", "trade_qty", "order_qty",
                                               "bid_sizes", "ask_sizes")] for r in req["rows"]]])

        summary = experiment(Design(scenario=scenario), Local(), emit=record)
        if not idx:
            visible = trace
        check(visible == trace, "observer input differs across scenarios")
        card, = summary["cards"]
        windows.append(card["lifetime"]["windows"])
        tabs.append(f'<button type="button" data-scenario="{idx}" aria-pressed="{str(not idx).lower()}">'
                    + escape(LABELS[scenario]) + '</button>')
        panels.append(f'<div data-panel="{idx}" {"" if idx == 0 else "hidden"}>'
                      + _article(card, idx + 1) + '</div>')
    data = json.dumps([visible, windows], ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")
    template = Path(__file__).with_name("showcase.html.in").read_text(encoding="utf-8")
    return (template.replace("@@STYLE@@", _CSS).replace("@@PANELS@@", "".join(panels))
            .replace("@@TABS@@", "".join(tabs)).replace("@@DATA@@", data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    path = parser.parse_args().file
    path.parent.mkdir(parents=True, exist_ok=True)
    html = build()
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(html)
    print(path.resolve())
