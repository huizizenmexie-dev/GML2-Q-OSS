"""Two narrow interfaces. The offline peer sees precisely the same payloads."""
import json
from pathlib import Path
from statistics import mean
import time

from .._common import check, digest
from .protocol import ORIGINS


class Local:
    """Deterministic demonstration, never a proxy for actual model performance."""
    def __init__(self):
        self.starts = {}
        self.agreement = {k: [] for k in ("book", "order", "trade")}

    def __call__(self, role, request):
        if role == "grokbot":
            best = max(request["candidates"], key=lambda k: request["candidates"][k]["mean_gain"])
            return dict(action="freeze", candidate=best,
                        reason="开发组同一批有标签事件上，等日权重的 Brier 改善最大。")
        day, cut = request["day"], request["cut"]
        rows = request["rows"]
        past = self.starts.pop((day, cut - 2), None)
        if past:
            for left, now in zip(past, rows):
                if None in (left["mid_x2"], now["mid_x2"]):
                    continue
                change = now["mid_x2"] - left["mid_x2"]
                for key in self.agreement:
                    if left[key]:
                        self.agreement[key].append((left[key] > 0) == (change > 0))
        if cut in ORIGINS:
            self.starts[day, cut] = rows
        scores = {k: mean(v) for k, v in self.agreement.items() if v}
        if not request["last_cut"]:
            return dict(action="observe", note=f"已观察 {len(self.agreement['book'])} 对到期变化。")
        if not scores or max(abs(p - .5) for p in scores.values()) < .15:
            return dict(action="abstain", note="观察期内没有超过探索阈值的方向差异。")
        feature = max(scores, key=lambda k: abs(scores[k] - .5))
        direction = 1 if scores[feature] > .5 else -1
        name = {"book": "一档委买卖量差", "order": "净委托量", "trade": "主动成交净量"}[feature]
        sign = "同向" if direction == 1 else "反向"
        return dict(action="register", note=f"观察期内{name}与后续涨跌同向率为 {scores[feature]:.1%}。",
                    cards=[dict(id="H1", claim=f"{name}的方向与未来 60 秒中间价变动{sign}。",
                                mechanism=f"假设{name}反映失衡，短期价格出现{sign}调整。",
                                falsifier="若后续跨日验证不能超过固定基准及错位对照，停止挖掘。",
                                rule=dict(feature=feature, direction=direction, min_abs=0, state="any"))])


def _unique(items):
    check(len(dict(items)) == len(items), "duplicate JSON field")
    return dict(items)


def read_packet(path):
    check(not path.is_symlink(), "unexpected symbolic link")
    with path.open("rb") as f:
        data = f.read(1_048_577)
    check(len(data) <= 1_048_576, "packet too large")
    value = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
    check(type(value) is dict, "expected JSON object")
    return value


def write_packet(path, obj):
    temp = path.with_suffix(".tmp")
    with temp.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False, sort_keys=True)
    temp.replace(path)


class Mailbox:
    """Issue one request, pause the replay, and accept one matching response."""
    def __init__(self, directory, roles, timeout):
        self.root = Path(directory)
        self.roles = roles
        self.timeout = timeout
        self.local = Local()
        self.seq = 0
        self.root.mkdir(parents=True, exist_ok=False)
        for name in roles:
            (self.root / name).mkdir()

    def __call__(self, role, request):
        if role not in self.roles:
            return self.local(role, request)
        self.seq += 1
        name = self.root / role / f"{self.seq:05d}"
        ident = digest(dict(seq=self.seq, role=role, request=request))
        write_packet(name.with_suffix(".request.json"), dict(request_id=ident, request=request))
        answer = name.with_suffix(".response.json")
        print(f"Waiting for {answer}", flush=True)
        end = time.monotonic() + self.timeout
        while not answer.exists():
            if time.monotonic() >= end:
                raise TimeoutError("missing response, replay stopped")
            time.sleep(.1)
        packet = read_packet(answer)
        check(set(packet) == {"request_id", "response"} and packet["request_id"] == ident,
              "response for a different request")
        return packet["response"]

    def close(self):
        write_packet(self.root / "closed.json", dict(requests=self.seq))
