"""One forward pass. Neither observer nor miner receives the controller or scores."""
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from .._common import check, digest
from ..datahub import Labels
from ..datahub.schema import DAY, uint
from . import VERSION
from .lifetime import summarize
from .protocol import (DEV_SIZE, FACTORS, FEATURES, ORIGINS, TARGET, fields,
                       validate_mining, validate_registration)
from .scoring import (HORIZON, MIN_PAIRS, VALIDATE_DAYS, daily, issue,
                      mine_grid, paired, settle, validate)
from .synthetic import CUTS, SCENARIOS, STEP_MS, frames

DISCOVERY_DAYS = 3
DELAYS = (0, 1, 3, 5, 10, 20)


@dataclass(frozen=True)
class Design:
    scenario: str = "burst"
    seed: int = 17
    days: int = 33
    mine_lag: int = 1
    delivery_lag: int = 1
    delta: float = .012
    roles: tuple = ()

    def __post_init__(self):
        check(self.scenario in SCENARIOS and uint(self.days, 1, 366) and uint(self.seed),
              "synthetic scenario, integer seed and 1 to 366 sessions required")
        check(uint(self.mine_lag, 0, 366) and uint(self.delivery_lag, 0, 366),
              "nonnegative simulation lags required")
        check(type(self.delta) is float and 0 < self.delta < .0475, "invalid gain threshold")
        check(type(self.roles) is tuple and self.roles in
              ((), ("astra",), ("grokbot",), ("astra", "grokbot")), "invalid exchange roles")

    def protocol(self):
        config = asdict(self)
        for key in ("seed", "scenario"):
            del config[key]
        return dict(config, version=VERSION, dev_size=DEV_SIZE, target=TARGET, horizon=HORIZON,
                    step=STEP_MS, origins=ORIGINS, observation_days=DISCOVERY_DAYS,
                    validation_days=VALIDATE_DAYS, min_pairs_per_day=MIN_PAIRS,
                    baseline=.5, delays=DELAYS, width=5, factors=FACTORS,
                    placebo="rotate eligible development forecasts by one at each origin")


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class Trial:
    def __init__(self, proposal, design, frame, clock, log):
        self.design, self.clock, self.log = design, clock, log
        self.start = frame["day"]
        self.proposal = deepcopy(proposal)
        self.card = dict(proposal, clocks={}, pin=digest(proposal), status="PENDING",
                         shadow=[], frozen=[], final=[], validation=validate([], design.delta))
        self.dev, self.training, self.blind = [], [], []
        self.mark("T0", frame, proposal=proposal, pin=self.card["pin"])

    def mark(self, name, frame, **extra):
        at = dict(t=frame["t"], day=frame["day"], utc=self.clock())
        self.card["clocks"][name] = at
        self.log(name, id=self.card["id"], at=at, **extra)

    def close_day(self, frame, today, inputs, ask):
        c, d = self.card, self.design
        day = frame["day"]
        age = day - self.start
        blind = [r for r in today if not r["dev"]]
        self.blind.extend(blind)
        if age == 0:
            # A mid-session freeze can earn a partial D0, never a full D1.
            c["intraday"] = daily(blind, day, day)
            return
        c["shadow"].append(daily(blind, day, self.start))
        if "T2" in c["clocks"]:
            c["frozen"].append(daily(blind, day, c["clocks"]["T2"]["day"], "frozen"))
        if "T3" in c["clocks"]:
            c["final"].append(daily(blind, day, c["clocks"]["T3"]["day"], "final"))
        if age <= VALIDATE_DAYS:
            dev = [r for r in today if r["dev"]]
            stats = daily(dev, day, self.start)
            stats["placebo"] = daily(dev, day, self.start, "placebo")["gain"]
            self.dev.append(stats)
            self.training.append([(inputs[r["origin"], r["code"]], r["y"])
                                  for r in dev if r["reason"] == "OK"])
            c["validation"] = validate(self.dev, d.delta)
        if age == VALIDATE_DAYS:
            self.mark("T1", frame, validation=c["validation"])
            if c["validation"]["status"] != "PASS":
                c["status"] = "REJECTED" if c["validation"]["status"] == "FAIL" else "INSUFFICIENT"
        if c["validation"]["status"] != "PASS":
            return
        if age == VALIDATE_DAYS + d.mine_lag:
            samples = [[{k: obs[k] for k in (*FEATURES, "spread", "code")} | {"up": y}
                        for obs, y in pairs] for pairs in self.training]
            req = dict(protocol=VERSION, target=TARGET, proposal=self.proposal,
                       development_only=samples, weight_budget=400,
                       validation=c["validation"], candidates=mine_grid(c["rule"], self.training),
                       pin=c["pin"], cutoff=c["clocks"]["T1"]["t"])
            reply = ask("grokbot", req)
            name = validate_mining(reply)
            c["mining"] = reply
            if name is None:
                c["status"] = "NOT_MINED"
                return
            formula = (FACTORS[name] if isinstance(name, str)
                       else "p = .5 + round(sum(weights[k] * feature[k])) / 1000")
            c.update(factor=name, formula=formula, status="FROZEN",
                     factor_pin=digest([c["pin"], name, formula]))
            self.mark("T2", frame, factor=name, factor_pin=c["factor_pin"])
        if c["status"] == "FROZEN" and age == VALIDATE_DAYS + d.mine_lag + d.delivery_lag:
            c["status"] = "DELIVERED"
            self.mark("T3", frame, factor_pin=c["factor_pin"])

    def finish(self):
        c = self.card
        c["comparison"] = paired(self.blind)
        c["lifetime"] = summarize(c["shadow"], delta=self.design.delta, delays=DELAYS)
        c["factor_lifetime"] = summarize(c["frozen"], delta=self.design.delta, delays=DELAYS)
        c["delivered_lifetime"] = summarize(c["final"], delta=self.design.delta, delays=DELAYS)
        return c


def experiment(design, peer, *, emit=None, release=None, clock=utc):
    """Release scored rows only after the last cut. Inputs to peers are detached."""
    log = emit if emit is not None else lambda kind, **values: None
    protocol = design.protocol()
    log("design", protocol=protocol, plan=asdict(design))

    def ask(role, request):
        response = deepcopy(peer(role, deepcopy(request)))
        log("exchange", role=role, request=request, response=response)
        return response

    trials, settled = [], []
    labels, pending = Labels((HORIZON,)), {}
    observing = True
    count = 0
    for frame in frames(design.scenario, design.seed, design.days):
        count += 1
        day, t = frame["day"], frame["t"]
        cut = (t % DAY) // STEP_MS
        check((day - 1) * CUTS + cut == count, "discontinuous schedule")
        if cut == 1:
            today, inputs = {}, {}
        values = [fields(row) for row in frame["rows"]]
        # Registering at t cannot receive a forecast issued at or before t.
        issue_now = bool(trials) and cut in ORIGINS
        for result in labels.push(frame, issue=issue_now):
            for forecast in pending.pop(result["origin"]):
                scores = list(settle(forecast, result))
                today.setdefault(forecast["id"], []).extend(scores)
                settled.extend(scores)
        if issue_now:
            dev = 1 <= day - trials[0].start <= VALIDATE_DAYS
            if dev:
                inputs.update({(t, v["code"]): v for v in values[:DEV_SIZE]})
            pending[t] = []
            for trial in trials:
                forecast = issue(trial.card, frame, values, dev)
                pending[t].append(forecast)
                log("prediction", forecast=forecast)
        if observing:
            last = count == DISCOVERY_DAYS * CUTS
            req = dict(protocol=VERSION, target=TARGET, day=day, cut=cut, t=t, last_cut=last,
                       rows=values[:DEV_SIZE], features=FEATURES, origins=ORIGINS)
            response = ask("astra", req)
            proposals = validate_registration(response)
            trials = [Trial(p, design, frame, clock, log) for p in proposals]
            observing = response["action"] == "observe" and not last
        if cut == CUTS:
            check(not pending and not labels.pending(), "unresolved within-session target")
            for trial in trials:
                trial.close_day(frame, today.get(trial.card["id"], []), inputs, ask)
            log("close", day=day, prefix=frame["prefix"])
    check(count == CUTS * design.days, "incomplete path")
    cards = [trial.finish() for trial in trials]
    summary = dict(version=VERSION, design_hash=digest(protocol), scenario=design.scenario,
                   seed=design.seed, days=design.days, frames=count,
                   mode="exchange" if design.roles else "offline", roles=list(design.roles),
                   synthetic_only=True, cards=cards, release=False, target=TARGET)
    log("unseal", summary=digest(summary), outcomes=digest(settled))
    if release is not None:
        release(settled)
    return summary
