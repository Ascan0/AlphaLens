"""An editable, restricted strategy language. Model output never runs as code."""

import json
import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

from agent import llm

FIELDS = {
    "range": "区间振幅 %",
    "volume": "3 日均量 / 此前 20 日均量",
    "return": "区间涨幅 %",
    "high": "收盘 / 前 20 日最高价",
    "strength": "20 日相对市场强度 %",
    "close": "收盘价",
    "vol": "20 日波动率 %",
    "pe": "市盈率",
    "roe": "ROE %",
    "cap": "市值（亿元）",
    "rsi": "RSI",
    "ma": "收盘 / 均线",
    "draw": "距窗口最高收盘 %",
    "turnover_rate": "换手率 %",
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Rule(Strict):
    metric: Literal[
        "range",
        "volume",
        "return",
        "high",
        "strength",
        "close",
        "vol",
        "pe",
        "roe",
        "cap",
        "rsi",
        "ma",
        "draw",
        "turnover_rate",
    ]
    op: Literal["<", "<=", ">", ">=", "="]
    value: float = Field(ge=-1e9, le=1e9)
    days: int = Field(default=20, ge=1, le=250)


class Case(Strict):
    code: str = Field(pattern=r"^[A-Za-z0-9.]{1,16}$")
    day: date
    like: bool
    known_on: date | None = Field(default=None, exclude_if=lambda x: x is None)

    @model_validator(mode="after")
    def maturity(self):
        if self.known_on and self.known_on < self.day:
            raise ValueError("案例确认日不能早于观察日")
        return self


class Strategy(Strict):
    rules: list[Rule] = Field(default_factory=list, max_length=24)
    join: Literal["all", "any"] = "all"
    rank: Literal["volume", "strength", "vol", "return", "model"] = "volume"
    count: int = Field(default=10, ge=1, le=50)
    cases: list[Case] = Field(default_factory=list, max_length=25)
    match: Literal["mean", "best"] = "mean"
    shape_weight: float = Field(default=0.55, ge=0, le=1)
    objective: Literal["median", "positive"] = "median"
    factors: bool = False
    experiment: str | None = Field(default=None, pattern=r"^[a-f0-9]{12}$")
    _artifact: dict | None = PrivateAttr(default=None)
    penalty: float = Field(default=0.5, ge=0, le=2)

    @model_validator(mode="after")
    def valid(self):
        if self.experiment and (self.rank != "model" or self.cases):
            raise ValueError("固定模型与案例请分别评估")
        if len({(c.code, c.day) for c in self.cases}) != len(self.cases):
            raise ValueError("同一时点的案例只能标注一次")
        return self


class Plan(Strict):
    cash: float = Field(default=100000, ge=1000, le=1e9)
    interval: int = Field(default=20, ge=2, le=120)
    fee: float = Field(default=3, ge=0, le=200)
    tax: float = Field(default=5, ge=0, le=200)
    slip: float = Field(default=5, ge=0, le=200)
    floor: float = Field(default=5, ge=0, le=100)
    stop: float = Field(default=0, ge=0, le=100)


def conflicts(s):
    if s.join == "any":
        return []
    groups = {}
    for r in s.rules:
        k = (r.metric, r.days if r.metric in ("range", "return", "ma", "draw") else 0)
        groups.setdefault(k, []).append(r)
    errors = []
    for (key, _), rs in groups.items():
        lo = max(((r.value, r.op == ">") for r in rs if ">" in r.op or r.op == "="), default=(-1e10, False))
        hi = min(((r.value, r.op != "<") for r in rs if "<" in r.op or r.op == "="), default=(1e10, True))
        if lo[0] > hi[0] or (lo[0] == hi[0] and (lo[1] or not hi[1])):
            errors.append(FIELDS[key] + " 上下限冲突，请修改")
    return errors


class Intent(Strict):
    text: str = Field(min_length=1, max_length=1500)
    current: Strategy
    use_model: bool = False


class Proposal(Strict):
    rules: list[Rule] = Field(max_length=24)
    join: Literal["all", "any"] = "all"
    notes: list[str] = Field(max_length=20)
    unresolved: list[str] = Field(max_length=20)


def interpret(req):
    if req.use_model:
        prompt = (
            "你只草拟当前所选市场的股票筛选条件（沪深京或港股），价格和市值按该市场计价，不做汇率转换，禁止执行代码、买卖、假定有行情。只输出 JSON。"
            "用户的修改只改指定字段，保留其他条件。百分数用百分值，倍数用原值。仅 range,ma,return,draw 使用 days，其他保持20。"
            "notes逐条列原话、公式与建议假设。无法支持、否定不清、需要澄清、涉及交易、混合嵌套逻辑都放入 unresolved，"
            "不得忽略约束或用代理擅自替代。"
            + "指标"
            + json.dumps(FIELDS, ensure_ascii=False)
            + "结构"
            + json.dumps(Proposal.model_json_schema())
        )
        payload = {"original": req.current.model_dump(exclude={"cases"}), "request": req.text}
        try:
            obj = llm.chat_json(
                [
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ]
            )
            return Proposal.model_validate(obj)
        except Exception as exc:
            raise ValueError("模型调用失败或返回非法条件。请检查设置或关闭模型，保留原草稿。") from exc
    return local_parse(req)


def local_parse(req):
    original = req.current
    rules = list(original.rules)
    notes = []
    pending = []

    def add(key, op, val, days=20):
        nonlocal rules
        if re.search("改|调整|换成|放宽|收紧", part):
            rules = [r for r in rules if not (r.metric == key and (r.op[0] == op[0] or key == "high"))]
        new = Rule(metric=key, op=op, value=val, days=days)
        if new not in rules:
            rules.append(new)
        notes.append(f"“{part}” → {FIELDS[key]} {op} {val:g}")

    last_metric = ""
    for part in re.split(r"[,，。；;、\n]|并且|同时|而且|以及|但是|且", req.text):
        part = re.sub(r"\s+", "", part)
        if not part:
            continue
        if not last_metric and rules:
            last_metric = {"cap": "市值", "volume": "量比", "return": "涨幅", "pe": "市盈率"}.get(rules[-1].metric, "")
        if re.match(r"(?:低于|大于|小于|超过|高于|至少|至多|不超过|不低于|不高于|[<>])", part):
            part = last_metric + part
        last_metric = next((x for x in ["市值", "量比", "涨幅", "市盈率", "换手率", "股价"] if x in part), "")
        if "收盘没过" in part or part == "收盘不突破":
            add("high", "<=", 1)
            continue
        if "盘中冲过没关系" in part and "收盘" in req.text:
            continue
        if "错杀" in part:
            pending.append("“错杀”指近期跌幅较大，还是估值处于自身低位？当前可用区间涨幅，无法直接判断错杀。")
            continue
        if "吸筹" in part:
            pending.append("日线无法判断主力动机。是否改用横盘和放量作为观察条件？")
            continue
        if re.search(
            "或|吸筹|错杀|一定|保证|涨停|行业|剔除|亏损|交易(?!日)|回测|建仓|买入|卖出|帮我买|排除|ST|股息|财报|分红|不放量|不是|非银",
            part,
            re.I,
        ):
            pending.append(part + "：请拆分或明确代理条件；交易请使用计划页")
            continue
        m = re.search(r"(\d+)(?:个交易日|个?月|日|天)", part)
        days = int(m[1]) * (20 if "月" in m[0] else 1) if m else None
        if days is not None and not 1 <= days <= 250:
            pending.append("窗口仅支持 1 至 250 个交易日")
            continue
        if days and re.fullmatch(r"(?:只|把)?(?:改成|改为|换成|调整为)?\d+(?:个交易日|个?月|日|天)", part):
            windows = [r for r in rules if r.metric in ("range", "return", "ma", "draw")]
            if len(windows) != 1:
                pending.append("请指定修改横盘窗口、涨幅窗口还是均线周期")
            else:
                rules = [r.model_copy(update={"days": days}) if r is windows[0] else r for r in rules]
                notes.append(f"只修改{FIELDS[windows[0].metric]}的窗口为 {days} 日")
            continue
        old = len(notes)
        if re.search("只改|窗口|周期", part) and days and len(rules):
            metric = next(
                (k for name, k in [("横盘", "range"), ("涨幅", "return"), ("均线", "ma")] if name in part), None
            )
            if metric and sum(r.metric == metric for r in rules) == 1:
                rules = [r.model_copy(update={"days": days}) if r.metric == metric else r for r in rules]
                notes.append(f"只修改{FIELDS[metric]}的窗口为 {days} 日")
                continue
        if re.search("横盘|整理|振幅", part):
            n = re.search(r"(\d+(?:\.\d+)?)%", part)
            add("range", "<" if re.search("低于|小于|<(?!=)", part) else "<=", float(n[1]) if n else 25, days or 60)
        if re.search("放量|量比|启动", part):
            if "量比" in part and re.search(r"量比(?:等于|=(?!=))", part):
                equal = re.search(r"(?:等于|=)([0-9.]+)", part)
                if equal:
                    add("volume", "=", float(equal[1]))
                    continue
            n = re.search(r"(\d+(?:\.\d+)?)倍", part) or re.search(
                r"(?:于|比|过|少|多|改为|改成|[<>=≤≥])(\d+(?:\.\d+)?)", part
            )
            if re.search("上限|不高于|(?<!不)低于|小于|不超过|<|≤|至多", part) and n:
                add("volume", "<" if re.search("低于|小于|<(?!=)", part) else "<=", float(n[1]))
            else:
                add("volume", ">" if re.search("高于|大于|超过|>(?!=)", part) else ">=", float(n[1]) if n else 1.5)
            if "温和" in part and "不设上限" not in part:
                pending.append("温和放量是否还要限制上限？可手工加量比上限或确认不设上限。")
            if "启动" in part and "放量" not in part:
                pending.append("启动暂用放量衡量，也可改为相对抗跌。请选择。")
        if re.search("没.*大涨|不.*大涨|未.*大涨|涨幅不大", part):
            add("return", "<", 10, days or 10)
        if re.search("突破|冲出", part):
            add("high", "<=" if re.search("不|未|没|别", part) else ">", 1)
        if "抗跌" in part:
            add("strength", ">", 0)
        if "跌不下去" in part:
            add("vol", "<", 2)
            pending.append("暂用低波动描述跌不下去，是否更关注相对市场抗跌？")
        if "均线" in part and days:
            add("ma", "<" if "下" in part or "跌破" in part else ">", 1, days)
        if len(notes) == old:
            for word, key in [
                ("市盈率|pe", "pe"),
                ("市值", "cap"),
                ("roe|净资产收益率", "roe"),
                ("涨幅|涨跌幅", "return"),
                ("换手率", "turnover_rate"),
                ("股价|收盘价", "close"),
                ("rsi", "rsi"),
                ("波动率", "vol"),
            ]:
                if re.search(word, part, re.I):
                    mm = re.search(
                        r"(不高于|不低于|不超过|低于|大于|小于|超过|高于|至少|至多|<=|>=|<|>|=|≤|≥|超|改成|改为)(-?\d+(?:\.\d+)?)",
                        part,
                    )
                    if mm:
                        op = next(
                            (
                                k
                                for k, ops in {
                                    "<=": ["不超过", "不高于", "至多", "≤"],
                                    ">=": ["至少", "不低于", "≥"],
                                    "<": ["低于", "小于"],
                                    ">": ["超过", "超", "高于", "大于"],
                                }.items()
                                if mm[1] in ops
                            ),
                            mm[1],
                        )
                        if op in ("改为", "改成"):
                            choices = [r.op for r in rules if r.metric == key]
                            if len(choices) != 1:
                                break
                            op = choices[0]
                        add(key, op, float(mm[2]), days or 10)
                    break
        if len(notes) == old:
            pending.append("未解析：" + part)
        elif len(
            re.findall(r"市盈率|市值|roe|净资产收益率|换手率|收盘价|股价|rsi|涨幅|波动率", part, re.I)
        ) > 1 or re.search(r"万亿|万元|亿元以外|小盘|利润|年报|回撤|龙头|均线金叉", part):
            pending.append("请核对复合条件和单位，必要时拆开输入：" + part)
    return Proposal(rules=rules, join=original.join, notes=notes[:20], unresolved=pending[:20])


class TradePlan(Plan):
    slots: int = Field(default=10, ge=1, le=50)
