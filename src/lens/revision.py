"""Resolve a single explicit edit against the authorized working copy."""

import re

from .rules import FIELDS, Proposal
from .semantics import OPS, WORDS, compact

_NAMES = {**WORDS, "横盘": "range", "均线": "ma", "回撤": "draw", "突破": "high", "放量": "volume"}
_TARGET = (
    r"(?:第(?P<number>\d+)条(?:条件)?|(?:(?:近|过去|最近)?(?P<days>\d+)(?:个)?(?:交易日|日|天))?"
    r"(?P<name>" + "|".join(_NAMES) + r")(?:的)?(?P<side>上限|下限|窗口|周期)?(?:条件|限制)?)"
)
_CHANGE = re.compile(
    r"(?:请|帮我|只|把|将)*" + _TARGET + r"(?:改成|改为|改到|换成|调整为|调至|放宽到|收紧到|设为)"
    r"(?P<op>" + "|".join(sorted(OPS, key=len, reverse=True)) + r")?"
    r"(?P<value>-?\d+(?:\.\d+)?)(?P<unit>万亿|亿|倍|%|元|个交易日|交易日|日|天)?",
    re.I,
)
_DELETE = re.compile(r"(?:请|帮我|只|把|将)*(?:删除|去掉|移除|取消)" + _TARGET, re.I)
_WINDOWS = {"range", "return", "draw", "ma"}


def describe(rule):
    window = f"{rule.days} 日" if rule.metric in _WINDOWS else ""
    return f"{window}{FIELDS[rule.metric]} {rule.op} {rule.value:g}"


def revision(text, current):
    """Return a proposal and selectable clarifications, or None for a different intent."""
    q = compact(text).rstrip("。,.！")
    if re.fullmatch(r"(?:只)?(?:改为|改成|换成|调整为)\d+(?:个交易日|日|天)", q):
        windows = [i for i, r in enumerate(current.rules) if r.metric in _WINDOWS]
        if len(windows) == 1:
            q = f"第{windows[0] + 1}条" + q.removeprefix("只")
    change = _CHANGE.fullmatch(q)
    m = change or _DELETE.fullmatch(q)
    if not m:
        # Never let a partial parse drop a window or ignore a second requested edit.
        if current.rules and re.search(r"(?:改成|改为|换成|改到|调整为|移除|去掉|删除|取消|收紧到|放宽到)", q):
            return Proposal(
                rules=current.rules,
                join=current.join,
                notes=[],
                unresolved=["请每次修改一条，例如“近10日涨幅上限改为6%”或“删除第2条”。"],
            ), []
        return None
    rules = list(current.rules)

    def clarify(message, choices=None):
        return Proposal(rules=rules, join=current.join, notes=[], unresolved=[message]), choices or []

    if m["number"]:
        indices = [int(m["number"]) - 1] if 1 <= int(m["number"]) <= len(rules) else []
    else:
        metric = _NAMES.get(m["name"]) or _NAMES[m["name"].upper()]
        side = {"上限": "<", "下限": ">"}.get(m["side"])
        if change and change["op"]:
            sign = OPS[change["op"]][0]
            if side and sign != side:
                return clarify("上下限与比较方向矛盾，请重新指定。")
            side = sign
        indices = [
            i
            for i, r in enumerate(rules)
            if r.metric == metric
            and (not m["days"] or int(m["days"]) == r.days)
            and (not side or r.op.startswith(side))
        ]
    if not indices:
        return clarify("没有对应的原条件。请检查周期和上下限，或直接输入需要新增的完整条件。")
    if len(indices) > 1:
        options = []
        for i in indices:
            command = f"删除第{i + 1}条"
            if change:
                command = f"第{i + 1}条改为{change['op'] or ''}{change['value']}{change['unit'] or ''}"
            options.append(dict(label=describe(rules[i]), text=command))
        return clarify("有多条符合描述的条件，想改哪一条？其他条件将保持不变。", options)
    index = indices[0]
    old = rules[index]
    note = f"第 {index + 1} 条 · {describe(old)}"
    if change:
        unit = change["unit"]
        value = float(change["value"]) * (10000 if unit == "万亿" else 1)
        if unit in ("个交易日", "交易日", "天", "日") or m["side"] in ("周期", "窗口"):
            if (
                old.metric not in _WINDOWS
                or change["op"]
                or unit not in (None, "个交易日", "交易日", "日", "天")
                or not value.is_integer()
                or not 1 <= value <= 250
            ):
                return clarify("该条件无法使用这个周期，请核对指标及交易日数。")
            new = old.model_copy(update={"days": int(value)})
        else:
            allowed = {
                "cap": {"亿", "万亿"},
                "close": {"元"},
                "pe": {"倍"},
                "volume": {"倍"},
                "ma": {"倍"},
                "high": {"倍"},
                "rsi": set(),
            }.get(old.metric, {"%"})
            if abs(value) > 1e9 or (unit and unit not in allowed):
                return clarify("数值或单位和原条件不符，请核对后再修改。")
            new = old.model_copy(update={"value": value, "op": OPS.get(change["op"], old.op)})
        rules[index] = new
        note += " → " + describe(new)
    else:
        if len(rules) == 1 and not current.cases and current.rank != "model":
            return clarify("这是唯一的筛选条件。请先添加替代条件，或新建选股。")
        rules.pop(index)
        note = "移除" + note
    return Proposal(rules=rules, join=current.join, notes=[note + "，其余条件保留。"], unresolved=[]), []
