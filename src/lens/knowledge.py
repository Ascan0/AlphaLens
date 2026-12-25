"""Small, versioned retrieval corpus. Content is trusted local text, never executable."""

import re
from dataclasses import dataclass

from .retrieval import search

REVISION = "1.4"
ENGINE = "AlphaLens · engine.feature"
QLIB = "https://qlib.readthedocs.io/en/latest/component/workflow.html"
SK = "https://scikit-learn.org/stable/common_pitfalls.html#data-leakage"
HK = "https://www.hkex.com.hk/Services/Trading/Securities/Overview/Trading-Mechanism?sc_lang=en"


@dataclass(frozen=True)
class Card:
    key: str
    title: str
    pattern: str
    note: str
    source: str = ENGINE


CARDS = (
    Card(
        "base",
        "横盘与吸筹",
        "吸筹|洗盘|横盘|盘整|整理|蓄势|磨底|窄幅|震荡|盘了|平台|箱体|建仓痕迹|趴着",
        "横盘用窗口内最高价与最低价之比减一衡量。日线无法识别主力动机，吸筹只能作为待验证的解释。",
    ),
    Card(
        "volume",
        "量能变化",
        "温和放量|放量|量能|成交量|量比|量起来|量有所|量增|有量|缩量",
        "这里的量比是近 3 日均量除以前 20 日均量。它不等于实时分时量比，也不能证明资金流向。",
    ),
    Card(
        "start",
        "启动与突破",
        "启动|起飞|异动|蠢蠢欲动|刚抬头|要动|抬头|突破|走强|起势|发动|冒头|刚动",
        "收盘位置等于当日收盘除以前 20 日最高价。接近前高、收盘突破和相对走强是不同假设。",
    ),
    Card(
        "cool",
        "避免追高",
        "别追高|不要追高|不追高|没.*大涨|未.*大涨|涨幅不大|别涨太多|涨得不多|没怎么涨|没涨多少|还没涨|涨太多|别太高|不要涨太猛",
        "可限制最近交易日的累计涨幅。短期涨幅较小并不能排除长期估值过高。",
    ),
    Card(
        "defense",
        "抗跌与低波动",
        "低波|稳一点|稳健|稳当|稳一些|抗跌|扛跌|跌不动|跌不下去|波动小|别太颠|平稳|防御|稳点",
        "波动率取 20 日对数收益标准差的百分值。相对强度取 20 日涨幅减同市场中位数，抗跌与低波动可能给出相反结论。",
    ),
    Card(
        "value",
        "估值与错杀",
        "错杀|便宜|低估|估值|超跌|回撤较大|跌多了|跌得多|低位",
        "距离近期最高收盘的跌幅、短期下跌和低市盈率对应不同判断。使用市盈率时排除负数，缺少历史估值不能回填。",
    ),
    Card(
        "trend",
        "趋势延续",
        "趋势|走得强|多头|均线|慢牛|缓慢爬升|动量|持续上涨|往上走|向上爬",
        "价格高于均线与相对市场走强含义不同。均线条件使用收盘价除以窗口均价。",
    ),
    Card(
        "case",
        "历史正反例",
        "历史案例|相似|案例|反例|形态|像之前",
        "按收益路径和量价特征检索，负例扣分。相同标记不得作为自身匹配，回测从最后一个案例日之后开始。",
        "AlphaLens · engine.match / ledger.first_signal",
    ),
    Card(
        "factor",
        "因子与排序",
        "因子|特征|IC|排序",
        "因子库含 12 个量价特征。训练期自动筛选比较逐日秩相关均值的绝对值，相关性不能解释因果。",
        "AlphaLens · lab.train",
    ),
    Card(
        "ml",
        "训练与数据泄漏",
        "模型|训练|过拟合|机器学习|泄漏|样本外",
        "先按日期分割样本，训练期内完成预处理和选因子。反复参照同一验证区间调参会污染评估。",
        SK,
    ),
    Card(
        "record",
        "实验可追溯性",
        "实验|复验|机器学习|版本|模型库",
        "同时记录参数、数据标识、模型和指标，重新评估时明确引用对应版本。",
        QLIB,
    ),
    Card(
        "cost",
        "成本和成交",
        "回测|滑点|交易成本|模拟盘|压力测试|手续费",
        "本机组合按信号后下一交易日开盘尝试成交。压力测试将佣金、最低佣金、滑点和卖出税同时加倍。",
        "AlphaLens · ledger.replay / lens_research",
    ),
    Card(
        "hk",
        "港股交易单位",
        "港股|每手|碎股",
        "港交所区分整手与碎股交易。工作台按当前手数模拟整手，不能还原历史手数和全部成交机制。",
        HK,
    ),
    Card(
        "bias",
        "样本选择偏差",
        "幸存者偏差|成分股|复权|股票池|市场覆盖",
        "当前成分股回看会遗漏历史退出者。未复权日线可能混入除权除息跳变。",
        "AlphaLens · 行情说明",
    ),
)
BY_KEY = {c.key: c for c in CARDS}
THEMES = tuple(c.key for c in CARDS[:7])


def tags(text):
    return [c.key for c in CARDS if re.search(c.pattern, text, re.I)]


def retrieve(text, extra=()):
    ids = dict.fromkeys([*tags(text), *extra])
    return search(text) + [
        dict(key=k, title=BY_KEY[k].title, note=BY_KEY[k].note, source=BY_KEY[k].source, revision=REVISION)
        for k in ids
        if k in BY_KEY
    ][:8]
