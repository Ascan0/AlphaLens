"""Extract locked terms separately from editable research assumptions."""

import re
from typing import Literal

from pydantic import Field

from .knowledge import THEMES, retrieve, tags
from .rules import FIELDS, Rule, Strategy, Strict, conflicts

Theme = Literal["base", "volume", "start", "cool", "defense", "value", "trend"]


class Phrase(Strict):
    quote: str = Field(min_length=1, max_length=90)
    theme: Theme


class Meaning(Strict):
    phrases: list[Phrase] = Field(max_length=8)
    unsupported: list[str] = Field(default_factory=list, max_length=5)
    questions: list[str] = Field(max_length=5)
    objective: str = Field(min_length=1, max_length=120)


WORDS = {
    "股价": "close",
    "价格": "close",
    "收盘价": "close",
    "市值": "cap",
    "总市值": "cap",
    "市盈率": "pe",
    "PE": "pe",
    "ROE": "roe",
    "净资产收益率": "roe",
    "涨幅": "return",
    "涨跌幅": "return",
    "振幅": "range",
    "量比": "volume",
    "波动率": "vol",
    "换手率": "turnover_rate",
    "RSI": "rsi",
    "相对强度": "strength",
}
OPS = {
    "不高于": "<=",
    "不大于": "<=",
    "不超过": "<=",
    "不超": "<=",
    "小于等于": "<=",
    "大于等于": ">=",
    "不得超过": "<=",
    "至多": "<=",
    "最高": "<=",
    "不低于": ">=",
    "不少于": ">=",
    "至少": ">=",
    "高于": ">",
    "大于": ">",
    "超过": ">",
    "低于": "<",
    "小于": "<",
    "等于": "=",
    "≤": "<=",
    "≥": ">=",
    "<=": "<=",
    ">=": ">=",
    "<": "<",
    ">": ">",
    "=": "=",
}
NUM = re.compile(
    r"(?:(?:近|最近|过去)?(\d+)(?:个)?(交易日|日|天|月))?("
    + "|".join(WORDS)
    + r")(?:要|为|在|必须|需|应|限制在|改为|改成)*("
    + "|".join(sorted(OPS, key=len, reverse=True))
    + r")(-?\d+(?:\.\d+)?)(万亿|亿|%|倍|元)?",
    re.I,
)
UNSUPPORTED = "剔除新股|非科创|创业板|主板|ST股|市净率|成交额|股息|盈利增长|筹码集中|北交所|换手排名|排除ST|非ST|剔除ST|不要ST|不含ST|行业|板块|北向|机构净买|资金净流|净利润|分红|研报|公告|新闻|政策|消息面|龙虎榜|涨停|跌停|龙头|流通市值|复权|保证|必涨|金叉|死叉|连续涨|连续跌|突破后回踩"
NEG_HIGH = (
    r"(?:不(?:要|能|选|许)?|尚未|没(?:有)?|未|别|排除)(?:已经|已|刚|收盘|有|向上|选|那些|出现|发生|的|过|再|涨破)*突破"
)
NEG_VOL = r"(?:不要|别|不许|不能|不)(?:已经|明显|再|有|出现|选|大幅|过度|温和)*放量"


def compact(text):
    return re.sub(r"\s+", "", text).replace("％", "%").replace("，", ",").replace("、", ",")


def normalize(text):
    q = compact(text)
    q = q.replace("还没有大涨", "还没大涨").replace("不要大涨", "未大涨").replace("不要太高", "别太高")
    q = re.sub(r"(?:一个月|一月内)", "20日", q)
    q = q.replace("三个月", "60日").replace("两个月", "40日").replace("半年", "120日")
    q = re.sub(r"(横盘|整理|盘整)(?:了|近|约)?(\d+)(?:个)?(日|天|月)", r"\2\3\1", q)
    q = re.sub(
        r"(股价|市值|价格|市盈率|量比)(?:在|介于)?(\d+(?:\.\d+)?)([亿倍元]?)(?:到|至|~|-)(\d+(?:\.\d+)?)([亿倍元]?)",
        lambda x: f"{x[1]}>={x[2]}{x[3] or x[5]},{x[1]}<={x[4]}{x[5] or x[3]}",
        q,
    )
    q = re.sub(
        r"(股价|市值|市盈率|涨幅|量比|换手率)(\d+(?:\.\d+)?)(万亿|亿|%|倍|元)?(以内|以上|以下)",
        lambda x: f"{x[1]}{'>=' if x[4] == '以上' else '<='}{x[2]}{x[3] or ''}",
        q,
    )
    return q


def needs_study(text):
    q = compact(text)
    if re.search("多假设|多方案|几种方案|三种方案|不同假设|多种解释|对比方案", q):
        return True
    fuzzy = set(tags(q)).intersection(THEMES)
    return bool(
        fuzzy
        and re.search(
            r"吸筹|洗盘|启动|蓄势|起势|错杀|抗跌|扛跌|稳一点|稳健|慢牛|低位|温和放量|不追高|低估|跌不动|没怎么涨|蠢蠢欲动|(?:没|未).*大涨|要动|量起来|抬头|磨底|稳点|盘整|低波|窄幅|趴着|起飞",
            q,
        )
    )


def rule(metric, op, value, days=20):
    return Rule(metric=metric, op=op, value=value, days=days)


def distinct(items):
    return list(dict.fromkeys(items))


def unique_rules(rules):
    seen = {}
    for r in rules:
        seen[(r.metric, r.op, r.value, r.days if r.metric in ("range", "ma", "draw", "return") else 20)] = r
    return list(seen.values())


def explicit(text, current):
    locked = list(current.rules)
    issues = []
    if (current.join == "any" and current.rules) or re.search("或者|或是|或|任一", text):
        issues.append("存在“或”条件，请先在编辑器确认分组。多方案研究仅支持同时满足。")
    if bad := re.search(UNSUPPORTED, text, re.I):
        issues.append(f"“{bad[0]}”需要额外数据或时序条件，当前不能直接验证。请移除或改写。")
    if re.search(
        "不看|不用|排除|不要|别|不能|没有|不放量|不想",
        re.sub(NEG_HIGH + "|" + NEG_VOL + "|不要追高|别追高|不要涨太猛|不要大涨|别涨太多|还没有大涨", "", text),
    ):
        issues.append("存在尚未确认的否定条件，请用明确的指标上下限改写。")
    if re.search(NEG_HIGH, text):
        locked.append(rule("high", "<=", 1))
    if re.search("(?:必须|要求|收盘已|已经|只要|确认)突破", re.sub(NEG_HIGH, "", text)):
        locked.append(rule("high", ">", 1))
    if re.search(NEG_VOL, text):
        locked.append(rule("volume", "<=", 1))
    if re.search("缩量", text):
        locked.append(rule("volume", "<", 1))
    if re.search("不超过|至少|至多|低于|高于|大于|小于|不低于|[<>≤≥]", NUM.sub("", text)):
        issues.append("存在未识别的比较条件，请写成“指标 + 比较符 + 数值”。")
    for m in NUM.finditer(text):
        n, unit, word, op, num, suffix = m.groups()
        metric = WORDS.get(word) or WORDS[word.upper()]
        days = int(n or 20) * (20 if unit == "月" else 1)
        value = float(num) * (10000 if suffix == "万亿" else 1)
        allowed = {"cap": {"亿", "万亿"}, "close": {"元"}, "volume": {"倍"}, "pe": {"倍"}, "rsi": set()}.get(
            metric, {"%"}
        )
        if (suffix and suffix not in allowed) or not 1 <= days <= 250 or abs(value) > 1e9:
            issues.append(f"请检查“{m[0]}”的单位、数值和时间范围。")
            continue
        if n and metric not in ("return", "range") and not (days == 20 and metric in ("vol", "strength")):
            issues.append(f"{FIELDS[metric]} 暂不支持指定该时间窗口。")
        locked.append(rule(metric, OPS[op], value, days))
    rest = NUM.sub("", text)
    if re.search(
        r"\d+(?:\.\d+)?(?:[%倍亿元]|万|个点)|(?:市值|股价|量比|均线|涨幅|市盈率|ROE)\D{0,4}\d|(?:\d+)(?:到|至|-|~)\d+",
        rest,
        re.I,
    ):
        issues.append("数值或区间没有完整映射，请分开写出上下限及单位。")
    if len(locked) > 24:
        issues.append("固定条件超过 24 项，请精简后重试。")
    return unique_rules(locked), distinct(issues), rest


def translate(text, current, infer=None):
    q = normalize(text)
    locked, issues, rest = explicit(q, current)
    rest = re.sub(NEG_HIGH + "|" + NEG_VOL + "|(?:必须|要求|收盘已|已经|只要|确认)突破", "", rest)
    recognized = [k for k in tags(rest) if k in THEMES]
    if (
        re.search("不突破|已突破", q)
        and re.search("必须突破|确认突破", q)
        and any(r.metric == "high" and r.op == "<=" for r in locked)
    ):
        issues.append("突破与不突破不能同时满足，请保留一个。")
    questions = []
    objective = text[:120]
    mapped = []
    model_used = False
    if infer:
        facts = retrieve(q)
        meaning = infer(
            "你是策略语义分析员。仅对原文模糊词做分类。quote 必须逐字摘录。"
            "base=盘整或吸筹，volume=量能，start=启动，cool=避免追高，defense=防御，value=估值或超跌，trend=趋势。"
            "对完全不支持的硬条件在 unsupported 中逐字摘录。questions 仅提出可选的解释问题。吸筹和模糊量词会由本地生成多种代理，无需为此暂停。"
            "已锁定的条件不用重复。不得自创数值，不生成交易建议。",
            dict(question=text, locked=[r.model_dump() for r in locked], knowledge=facts),
            Meaning,
        )
        model_used = True
        objective = meaning.objective
        for x in meaning.phrases:
            if compact(x.quote) in rest and not (
                set(tags(x.quote)).intersection(THEMES) - {x.theme} and x.theme not in tags(x.quote)
            ):
                mapped.append(x.model_dump())
                recognized.append(x.theme)
        questions = meaning.questions
        for phrase in meaning.unsupported:
            if phrase and compact(phrase) in rest and not set(tags(phrase)).intersection(THEMES):
                issues.append(f"“{phrase}”缺少可验证的指标，需补充说明。")
    if re.search(NEG_VOL + "|缩量", q):
        recognized = [k for k in recognized if k != "volume"]
    if re.search(NEG_HIGH, q) and not re.search("启动|走强|抬头|起势|要动", q):
        recognized = [k for k in recognized if k != "start"]
    if not recognized and not locked and not current.cases and current.rank != "model":
        issues.append("希望看低波动、量能变化还是相对强度？请先说明至少一个特征。")
    if re.search(r"(\d+)(?:个)?(?:交易日|日|天|月)", rest) and not re.search(
        r"\d+(?:个)?(?:交易日|日|天|月)(?:横盘|盘整|整理|震荡|窄幅)", rest
    ):
        issues.append("存在未绑定的时间窗口，请将周期写在对应指标前。")
    w = re.search(r"(\d+)(?:个)?(交易日|日|天|月)(?:横盘|盘整|整理|震荡|窄幅)", rest) if "base" in recognized else None
    window = int(w[1]) * (20 if w[2] == "月" else 1) if w else 60
    if not 2 <= window <= 250:
        issues.append("横盘窗口需要 2 至 250 个交易日。")
        window = 60
    return dict(
        locked=[r.model_dump() for r in locked],
        issues=distinct(issues),
        themes=distinct(recognized),
        objective=objective,
        phrases=mapped,
        questions=questions,
        window=window,
        model=model_used,
    )


def variants(spec, current):
    """Vary a single interpretation while holding all other assumptions constant."""
    fixed = [Rule.model_validate(r) for r in spec["locked"]]
    themes = spec["themes"]
    n = spec["window"]
    no_break = any(r.metric == "high" and r.op in ("<", "<=") and r.value <= 1 for r in fixed)
    r = rule
    menu = {
        "base": [
            ("窄幅整理", [r("range", "<=", 15, n)]),
            ("常规平台", [r("range", "<=", 25, n)]),
            ("宽幅整理", [r("range", "<=", 35, n)]),
        ],
        "volume": [
            ("轻微增量", [r("volume", ">=", 1.05), r("volume", "<=", 1.4)]),
            ("温和放量", [r("volume", ">=", 1.2), r("volume", "<=", 2)]),
            ("明显增量", [r("volume", ">=", 1.5), r("volume", "<=", 2.5)]),
        ],
        "start": [
            ("靠近前高", [r("high", ">=", 0.95), r("high", "<=", 1)]),
            ("相对转强", [r("strength", ">", 0)]),
            ("站上均线", [r("ma", ">", 1)]) if no_break else ("收盘突破", [r("high", ">", 1)]),
        ],
        "cool": [
            ("轻涨以内", [r("return", "<=", 5, 10)]),
            ("限制短涨", [r("return", "<=", 10, 10)]),
            ("限制月涨幅", [r("return", "<=", 15, 20)]),
        ],
        "defense": [
            ("低波动", [r("vol", "<", 2)]),
            ("相对抗跌", [r("strength", ">", 0)]),
            ("回撤较浅", [r("draw", ">=", -5)]),
        ],
        "value": [
            ("偏离前高", [r("draw", "<=", -10, 60)]),
            ("短期超跌", [r("return", "<=", -8)]),
            ("正盈利低估值", [r("pe", ">", 0), r("pe", "<=", 20)]),
        ],
        "trend": [
            ("站上均线", [r("ma", ">", 1)]),
            ("跑赢市场", [r("strength", ">", 0)]),
            ("中期动量", [r("return", ">", 0, 60)]),
        ],
        "control": [
            ("原条件", []),
            ("增加低波动约束", [r("vol", "<", 2)]),
            ("增加相对强度约束", [r("strength", ">", 0)]),
        ],
    }
    key = next((k for k in ("start", "defense", "value", "volume", "base", "trend", "cool") if k in themes), "control")
    common = [x for k in themes if k != key for x in menu[k][1][1]]
    rows = []
    for name, extra in menu[key]:
        rules = unique_rules(fixed + common + extra)
        problems = list(spec["issues"])
        if len(rules) > 24:
            problems.append("组合超过 24 条规则，需精简。")
        elif rules:
            problems.extend(conflicts(Strategy(rules=rules)))
        elif not current.cases and current.rank != "model":
            problems.append("请先添加可检验条件。")
        if any(x["rules"] == [r.model_dump() for r in rules] for x in rows):
            continue
        rows.append(
            dict(
                id="ABC"[len(rows)],
                name=name,
                rules=[r.model_dump() for r in rules],
                issues=distinct(problems),
                vary=[r.model_dump() for r in extra],
            )
        )
    return rows
