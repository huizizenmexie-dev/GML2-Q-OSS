"""Offline run reader. The caller supplies an already unsealed summary."""
from html import escape
from math import ceil

SCENARIOS = {"burst": "短暂增强", "persistent": "持续增强", "recurrent": "间歇增强",
             "null": "发现后无效", "reversal": "方向反转"}
PATTERNS = {"insufficient": "观察期不完整", "no_pairs": "没有可评分配对",
            "no_early_gain": "前期未超过阈值", "below_baseline": "第二周低于基准", "late_gain": "第二周有增益",
            "sustained": "至第二周仍有增益", "recurrent_gain": "增益再次出现",
            "faded_by_day5": "第 5 日已回落至阈值内", "later_fade": "第二周回落至阈值内"}
STAGES = ("登记猜想", "验证裁决", "因子冻结", "交付完成")
STATES = {"INSUFFICIENT": "验证样本不足", "REJECTED": "验证未通过", "DELIVERED": "已交付", "NOT_MINED": "未形成因子",
          "PENDING": "待处理", "FROZEN": "已冻结", "PASS": "通过", "FAIL": "未通过",
          "INCOMPLETE": "未完成"}


def _text(value):
    return "—" if value is None else escape(str(value))


def _number(value):
    if value is None:
        return "—"
    return f"{value:+.4f}" if value else "0.0000"


def _timeline(clocks):
    items = []
    for i, title in enumerate(STAGES):
        clock = clocks.get(f"T{i}")
        stamp = _text(clock["utc"]) if clock else "—"
        day = f"D{int(clock['day']):02d}" if clock else "未到达"
        items.append(f'<li title="{stamp}"><b>T{i}</b> {title}<strong>{day}</strong></li>')
    return '<ol>' + ''.join(items) + '</ol>'


def _chart(card):
    """Pair by calendar day, never by the two paths' incompatible age keys."""
    shadow = {r["day"]: r for r in card["shadow"]}
    final = {r["day"]: r for r in card["final"]}
    if not (shadow or final):
        return '<p>暂无逐日观察记录。</p>'
    origin = int(card["clocks"]["T0"]["day"])
    end = max(shadow.keys() | final.keys())
    values = [abs(r["gain"]) for r in [*shadow.values(), *final.values()] if r["gain"] is not None]
    limit = max(1, ceil(max(values, default=0) * 100)) / 100
    bars, rows = [], []
    for day in range(origin + 1, end + 1):
        age = day - origin
        s, f = shadow.get(day, {}), final.get(day, {})
        gain, factor = s.get("gain"), f.get("gain")
        label = (f"D{day:02d} · 登记后第 {age} 日 · 原规则 {_number(gain)}"
                 f" · 交付因子 {_number(factor)}")
        if gain is None:
            marks = '<i class="gap"></i>'
        elif gain == 0:
            marks = '<i class="zero"></i>'
        else:
            y = 50 * gain / limit
            color = "up" if y > 0 else "down"
            marks = (f'<i class="{color}" style="height:{abs(y):.5f}%;'
                     f'bottom:{50 + min(0, y):.5f}%"></i>')
        if factor is not None:
            marks += f'<i class="dot" style="bottom:{50 + 50 * factor / limit:.5f}%"></i>'
        tick = str(age) if age == 1 or age % 5 == 0 else ""
        bars.append(f'<div class="bar" title="{label}">{marks}<span>{tick}</span></div>')
        phase = {"tight": "窄", "wide": "宽", "unknown": "未知"}.get(s.get("phase"), "—")
        rows.append(f'<tr><td>D{day:02d}</td><td>{age}</td><td>{phase}</td><td>{_text(s.get("n"))}</td>'
                    f'<td>{_number(gain)}</td><td>{_text(f.get("n"))}</td><td>{_number(factor)}</td></tr>')
    return f"""
    <div class="legend"><span>原规则优于基准</span><span>原规则低于基准</span><span>交付因子</span><span>原规则缺测</span></div>
    <div class="plot"><div class="axis"><span>+{limit:.2f}</span><span>0</span><span>−{limit:.2f}</span></div>
    <div class="scroll"><div class="bars" style="min-width:{len(bars)*9}px">{''.join(bars)}</div></div></div>
    <p class="center">自 T0 登记后经过的模拟交易日</p>
    <details><summary>核对逐日得分和样本量</summary><div class="scroll">
    <table><thead><tr><th>模拟日</th><th>登记后</th><th>价差</th><th>原规则 n</th><th>原规则增益</th>
    <th>因子 n</th><th>因子增益</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div></details>"""


def _delay(life):
    rows = []
    for w in life["windows"]:
        length = w["end"] - w["start"] + 1
        value = _number(w["mean_gain"]) if w["status"] == "complete" else "—"
        rows.append(f'<tr><td>{int(w["delay"])} 天</td><td>{int(w["start"])}–{int(w["end"])}</td>'
                    f'<td>{int(w["days"])}/{length}</td><td>{value}</td></tr>')
    return f"""
    <section><h3>研究延迟的影响</h3><p>固定 T0 原规则，延迟后观察相同长度的窗口。</p>
    <div class="scroll"><table><thead><tr><th>延迟</th><th>登记后天数</th><th>有效日</th>
    <th>日均增益</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
    <p>每日等权。缺失日保留原位，窗口不完整时不计算均值。部分窗口重叠。</p></section>"""


def _metrics(items):
    return '<dl>' + ''.join(f'<div><dt>{name}</dt><dd>{_number(v)}</dd></div>'
                            for name, v in items) + '</dl>'


def _compare(card):
    comparison = card["comparison"]
    if not card["clocks"].get("T3"):
        return "<p>未交付。原规则仍保留独立记录。</p>"
    if not comparison["n"]:
        return "<p>交付后暂无共同可评分样本。</p>"
    a, b = comparison["rule_gain"], comparison["factor_gain"]
    return (f'<p>交付后同一批 {int(comparison["n"]):,} 个配对样本，按样本等权。</p>' +
            _metrics([("原规则", a), ("交付因子", b), ("因子减原规则", b - a)]))


def _hypothesis(card):
    rule = card.get("rule")
    if not rule:
        return ""
    details = f"{rule['feature']} · {rule['state']} · |x| ≥ {rule['min_abs']} · 方向 {rule['direction']:+}"
    return (f'<p>{_text(card["mechanism"])}</p><p>可推翻条件　{_text(card["falsifier"])}</p>'
            f'<p>原规则　{_text(details)}</p>')


def _factor(card):
    if "factor" not in card:
        if "mining" in card:
            return f'<p>放弃原因　{_text(card["mining"]["reason"])}</p>'
        return ""
    windows = []
    for key, label in (("factor_lifetime", "定稿后 5 日"), ("delivered_lifetime", "交付后 5 日")):
        if key in card:
            windows.append((label, card[key]["windows"][0]["mean_gain"]))
    name = card["factor"]
    if isinstance(name, dict):
        name = ", ".join(f"{k}={v}" for k, v in sorted(name["weights"].items()))
    return (f'<p>因子　{_text(name)}<br><code>{_text(card["formula"])}</code></p>'
            f'<p>{_text(card["mining"]["reason"])}</p>' + _metrics(windows) +
            '<p>两段均按模拟日等权。定稿至交付间只做盲测，区间可能重叠。</p>')


def _article(card, index):
    life, valid = card["lifetime"], card["validation"]
    state = _text(STATES.get(card["status"], card["status"]))
    pattern = _text(PATTERNS.get(life["pattern"], life["pattern"]))
    decision = _text(STATES.get(valid["status"], valid["status"]))
    metrics = _metrics([("验证增益", valid["mean_gain"]), ("安慰剂增益", valid["placebo_gain"])])
    spans = [("early", "第 1–3 日"), ("day5", "第 5 日"),
             ("late", "第 6–10 日"), ("followup", "第 11–20 日")]
    evidence = [(name, life[key]["mean_gain"]) for key, name in spans if key in life]
    return f"""
    <article id="h{index}">
    <div class="row"><div class="tag">猜想 {index:02d}　/　{_text(card['id'])}</div><b>{state}</b></div>
    <h2>{_text(card['claim'])}</h2>
    {_hypothesis(card)}
    {_timeline(card["clocks"])}
    <section><div class="row"><h3>原规则逐日增益</h3><b>{pattern}</b></div>
    <p>增益 = 基准 Brier 损失 − 预测 Brier 损失。基准概率为 0.50，正值代表预测误差减少。</p>
    {_metrics(evidence) if evidence else ''}
    {_chart(card)}
    <p>原规则的描述性阈值 δ = {life['delta']:.4f}。单次回放无法确定真实寿命或证明市场状态复现。</p></section>
    <div class="split">{_delay(life)}
    <div class="stack"><section><div class="row"><h3>开发集验证</h3><b>{decision}</b></div>
    <p>开发样本 n = {int(valid['n']):,}。验证结果决定是否进入因子挖掘。</p>{metrics}</section>
    <section><h3>定稿与交付</h3>{_factor(card)}{_compare(card)}
    <p>原规则按 T0 后完整模拟日汇总。配对比较只取 T3 后共同可评分的事件。</p></section></div></div>
    </article>"""


def render(summary: dict) -> str:
    """Produce a self-contained UTF-8 document without scripts, fonts or data requests."""
    scenario = _text(SCENARIOS.get(summary["scenario"], summary["scenario"]))
    mode = _text({"offline": "离线演示", "exchange": "文件交接"}.get(summary["mode"], summary["mode"]))
    cards = summary["cards"]
    article = ''.join(_article(c, i) for i, c in enumerate(cards, 1))
    links = ''.join(f'<a href="#h{i}">#{i:02d}</a>' for i in range(1, len(cards) + 1))
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>GML2-Q · 猜想生命周期</title><style>{_CSS}</style></head>
<body><header><div class="wrap"><div class="row"><strong>GML2-Q　/　OSS</strong>
<span class="badge">合成数据 · 仅工程验证</span></div>
<h1>猜想生命周期</h1><p>{mode}　·　预设情境 {scenario}　·　种子 {int(summary['seed'])}</p>
<p>观察端　{("文件接入" if "astra" in summary.get("roles", []) else "本地示例")}　·　挖掘端　{("文件接入" if "grokbot" in summary.get("roles", []) else "本地示例")}</p>
<p>{int(summary['days'])} 个模拟交易日　·　{int(summary['frames']):,} 帧　·　{len(cards)} 条猜想</p>
{f'<nav>{links}</nav>' if len(cards)>1 else ''}</div></header>
<main class="wrap">{article or '<section>尚未登记可检验的猜想。</section>'}</main>
<footer class="wrap"><p>合成情境用于检验流程，不能推断实际市场收益或模型能力。</p>
<nav><a href="summary.json">运行摘要</a><a href="days.csv">逐日明细</a>
<a href="ledger.jsonl">事件记录</a><a href="knowledge.jsonl">研究卡</a></nav></footer></body></html>"""


_CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f3f6f8;color:#142e39;font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif;
font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.wrap{width:min(1080px,94%);margin:auto}
header{background:#102f41;color:#fff;padding:28px 0 34px;border-top:4px solid #3bc6a9}
.row,nav,.legend{display:flex;align-items:center;gap:10px 20px;flex-wrap:wrap}
.row{justify-content:space-between}
header strong,.tag{font:700 13px/1.6 ui-monospace,monospace;letter-spacing:.07em}
.badge{color:#95eddb;border:1px solid #306f71;padding:4px 12px;border-radius:22px;font-size:13px}
h1{font-size:clamp(30px,4.4vw,46px);line-height:1.25;margin:22px 0 12px}
h2{font-size:clamp(20px,2.4vw,27px);margin:8px 0 18px}
h3{font-size:18px;margin:0}
p{color:#516575;font-size:14px;margin:7px 0 0}
header p,header a{color:#c4d8e2}
article{padding:32px 0 0;scroll-margin:12px}
.tag,b,summary,a{color:#066a62}
article .row>b{font-size:14px;font-weight:600;background:#e0f2ef;padding:4px 10px;border-radius:6px}
ol,dl{padding:0;margin:16px 0;display:flex;gap:10px;flex-wrap:wrap}
li,dl>div{list-style:none;flex:1 1 120px}
li{border-left:2px solid #97b3bd;padding:0 12px;color:#516575;font-size:13px}
li b{margin-right:6px}
li strong,dd{display:block;color:#142e39;font-size:21px;font-weight:600}
section{padding:clamp(14px,2.5vw,26px);background:white;border:1px solid #dce5eb;border-radius:15px;min-width:0}
main:has(>section){padding-top:25px}
.split{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);margin-top:16px;gap:16px}
.stack{display:grid;gap:16px}
dl{margin-bottom:0}
dt{font-size:13px;color:#516575}
dd{margin:0}
.legend{font-size:13px;margin:15px 0 6px}
.legend span:before{content:'';display:inline-block;width:10px;height:10px;margin-right:6px;background:#148a79}
.legend span:nth-child(2):before,.down{background:#cc5b39}
.legend span:nth-child(3):before,.dot{background:#4f46bd;border-radius:50%}
.legend span:nth-child(4):before,.gap{background:repeating-linear-gradient(135deg,#d8e1e7 0 2px,#f2f6fa 2px 5px)}
.scroll{overflow-x:auto}
.plot{display:grid;grid-template-columns:52px 1fr;font-size:12px;color:#516575}
.axis{display:flex;flex-direction:column;justify-content:space-between;height:220px;margin-top:1px}
.bars{display:flex;height:200px;margin:11px 0 32px;position:relative;
background:linear-gradient(#e2e9ef 1px,transparent 1px) 0 0/100% 25%;border-bottom:1px solid #e2e9ef}
.bars:before{content:'';position:absolute;top:50%;height:1px;background:#97acb9;width:100%}
.bar{position:relative;flex:1}
.bar:hover{background:#304e7110}
.bar span{position:absolute;top:calc(100% + 6px);left:50%;transform:translateX(-50%)}
.bar:last-child span{left:auto;right:0;transform:none}
i{position:absolute;left:18%;width:64%;min-height:1px;border-radius:2px}
.up{background:#148a79}
.zero{bottom:50%;height:2px;background:#5e6971}
.gap{inset:0 18%}
.dot{left:50%;width:9px;height:9px;border:1px solid white;transform:translate(-50%,50%)}
.center{text-align:center;margin:0;font-size:13px}
details{border-top:1px solid #e2e9ef;margin:16px 0 10px;padding-top:10px}
summary{cursor:pointer;font-size:14px}
table{width:100%;border-collapse:collapse;font-size:14px;text-align:right;white-space:nowrap;margin:9px 0}
th,td{padding:9px 6px;border-bottom:1px solid #e2e9ef}
th{color:#516575;font-weight:500;font-size:13px}
th:first-child,td:first-child{text-align:left}
tbody tr:hover{background:#eff8f7}
footer{padding:17px 0 40px}
nav{margin-top:12px;font-size:14px}
@media(max-width:820px){.split{grid-template-columns:minmax(0,1fr)}li{flex-basis:40%}th,td{padding:8px 4px}}
@media print{body{background:#fff}header{background:#fff;color:#142e39;padding:8px 0}
header p,.badge{color:#142e39}nav{display:none}section{break-inside:avoid}*{print-color-adjust:exact}}
"""
