"""Local retrieval over versioned definitions and implementation notes, without network calls."""

import math
import re
from collections import Counter
from functools import lru_cache

# Each passage is tied to the calculation that the user can reproduce in this workspace.
PASSAGES = (
    (
        "annualized",
        "累计收益与年化",
        "年化|累计收益|组合净收益",
        "本工作台的组合净收益为期末净值除以初始资金再减一，包含未平仓市值。页面未把短期变化换算成年化收益。",
        "ledger.replay",
    ),
    (
        "slippage",
        "滑点方向",
        "滑点|冲击成本|成交价",
        "信号检验中买入开盘价乘以 1 加滑点率，卖出开盘价乘以 1 减滑点率。滑点用基点输入，100 个基点等于 1%。",
        "engine.outcome",
    ),
    (
        "allocation",
        "整手与组合权重",
        "仓位|持股数量|持仓数量|等权|权重",
        "目标名额限制每次入选数量。信号检验用等额预算估算，组合模拟受可用现金、整手和成交限制影响，实际权重可能偏离。",
        "ledger.Ledger / engine.outcome",
    ),
    (
        "momentum",
        "动量与涨幅",
        "动量|涨跌幅|累计涨幅|区间涨幅",
        "N 日涨幅采用当日收盘与 N 日前收盘的比值减一再乘 100。两端缺失时不能计算，未复权跳变可能形成异常信号。",
        "engine.change",
    ),
    (
        "range_def",
        "振幅与波动率",
        "横盘振幅|区间振幅|波动率|标准差",
        "区间振幅看最高价与最低价的比值。波动率用最近 20 段日对数收益的总体标准差乘 100，未做年化。两者反映的波动不同。",
        "engine.feature",
    ),
    (
        "peak",
        "距高点跌幅与组合回撤",
        "前高|高点|距窗口|个股回撤",
        "个股距高点幅度用当日收盘除以窗口最高收盘再减一，以百分数表示。组合最大回撤以历史账户净值峰值为基准，数值越负表示跌幅越大。",
        "engine.feature / ledger.step",
    ),
    (
        "liquidity",
        "量比与流动性",
        "流动性|量比|缩量|换手率",
        "量比使用个股近期和此前的平均成交量。换手率须由数据源提供。量比只表示相对变化，无法直接还原盘口深度或大额成交冲击。",
        "engine.feature / market.OPTIONAL",
    ),
    (
        "negative_pe",
        "负市盈率与低估值",
        "负市盈率|低估值|市盈率|低估",
        "仅用市盈率小于某阈值会同时纳入负值。低估值方案另设正值条件。比较前应核对口径、观察日期和缺失覆盖。",
        "semantics.variants",
    ),
    (
        "objective",
        "正收益与超额标签",
        "正收益|盈利概率|训练目标|跑赢中位数",
        "正收益标签以扣费后收益大于零为真。相对标签则比较同批可交易样本收益中位数。市场整体下跌时，两类标签可能相反。",
        "lab.train / engine.outcome",
    ),
    (
        "modelscore",
        "模型分数与概率",
        "模型分数|预测概率|树深|正则化",
        "逻辑回归和决策树的输出用来给样本排序。模型分数、案例相似度和规则分数的含义不同，不能直接互换或解释为未来胜率。",
        "lab.score / engine.rank",
    ),
    (
        "leakage",
        "案例日期与未来信息",
        "前视偏差|未来信息|穿越|冻结日",
        "当回看结果被用于确定正反例时，选取案例本身也使用了后续信息。研究自动带入的案例保留探索截止日，回测从其后开始。",
        "ledger.first_signal / engine.match",
    ),
    (
        "overlap",
        "重叠信号与样本独立性",
        "重复信号|重叠|独立样本|样本量",
        "同一证券在不同信号日可能被多次选入。批次、可评记录、独立证券数量应分开理解，不能把每一笔记录当作完全独立的实验。",
        "ledger.replay / research",
    ),
    (
        "execution",
        "信号、成交与持有期",
        "次日|买入|退出|成交|开盘|持有期|调仓",
        "信号日收盘选出候选，下个交易日开盘尝试买入。持有 H 个交易日后按开盘价评估，退出日为信号日加 H 加 1。",
        "engine.outcome",
    ),
    (
        "hitrate",
        "命中率与基准",
        "胜率|命中率|命中|跑赢|基准|超额",
        "研究回测按批次计算可评股票中净收益高于当期可交易样本中位数的比例，再对批次取等权平均。命中不保证绝对盈利。",
        "ledger.replay",
    ),
    (
        "eligibility",
        "样本覆盖与停牌",
        "可评|不可交易|缺失|停牌|涨跌停|覆盖",
        "开盘不可成交、资金不足一手或退出价格缺失等情况会减少可评数。需同时比较入选数和可评数。",
        "engine.tradable / outcome",
    ),
    (
        "drag",
        "双倍成本压力测试",
        "成本|滑点|佣金|税费|最低佣金|手续费",
        "用相同规则、区间和初始资金重放，将滑点、费率、最低佣金和卖出税同时加倍。整手约束可能改变成交数量。",
        "specialists.RiskAgent.stress",
    ),
    (
        "drawdown",
        "回撤和暂停",
        "最大回撤|回撤暂停|风险控制|止损",
        "净值与此前峰值比较得到回撤。触发计划中的回撤暂停可能缩短观测区间，应核对是否提前停止。",
        "ledger.step",
    ),
    (
        "labels",
        "训练标签成熟日",
        "成熟|标签|未来函数|泄漏|时间切分|训练集",
        "训练信号需要下一日开盘和持有期后的开盘价。固定实验要求训练标签退出日严格早于验证首日。",
        "lab.train",
    ),
    (
        "rankic",
        "秩相关与因子筛选",
        "秩相关|rank.?ic|IC值|选因子|因子筛选",
        "每一日分别计算因子与未来净收益的截面秩相关。仅用训练期截面的平均值绝对值筛选，负向因子也可能保留。",
        "lab.ic / train",
    ),
    (
        "case_score",
        "案例相似度和反例扣分",
        "相似度|案例|正例|反例|相似走势|形态",
        "取 20 段对数收益的方向相似度和六维量价特征的距离分数。正例取平均或最大值，再扣除最相似反例的加权分数。分数不是盈利概率。",
        "engine.match",
    ),
    (
        "mining",
        "自动发现历史正反例",
        "历史案例|类似走势|挖掘案例|案例发现|自动发现",
        "仅用探索期已到期信号。正例取接近正例特征中位数的样本，反例从不同证券和日期中找形态接近但未跑赢中位数的记录。案例冻结后才可回测。",
        "discovery.discover",
    ),
    (
        "holdout",
        "留出验证与重复挑选",
        "样本外|留出|过拟合|多重检验|自主迭代|验证期",
        "自主迭代先冻结改动再查看后段验证。重复看后段再调参会造成选择偏差。多次尝试后的最高历史收益不能作为未来收益预测。",
        "autonomy.explore",
    ),
    (
        "strength_def",
        "相对市场强度",
        "相对强度|相对转强|跑赢市场|强于市场",
        "近 20 日涨幅减同一股票池该日涨幅中位数，以百分点计。相对转强时绝对收益仍可能为负。",
        "engine.feature",
    ),
    (
        "snapshot",
        "估值快照与可用时间",
        "历史市盈率|市值|PE|估值|披露日",
        "当前快照中的市盈率和市值不代表历史各日都已知。回测遇到整期缺失时拒绝用最新值回填。",
        "ledger.first_signal",
    ),
    (
        "lots",
        "模拟资金与整手",
        "一手|手数|整手|资金不足|买不起",
        "每只股票按初始资金与目标持股数量估算额度。估算会考虑整手、滑点和最低费用，小额资金可能不足一手。",
        "engine.outcome",
    ),
    (
        "tracking_def",
        "日线跟踪口径",
        "跟踪|待核对|退出名单|排名下降",
        "使用本机最新已载入日线比较前 N 名。缺少行情时保留待核对状态，跨多个交易日只比较两个端点。",
        "tracking.evaluate",
    ),
    (
        "rolling",
        "滚动模型与固定模型",
        "滚动模型|固定模型|滚动训练|逻辑回归|决策树",
        "滚动排序逐信号日重新拟合。固定模型引用已完成实验的参数、市场和持有期，从验证首日起使用。",
        "engine.predict / lab.frozen",
    ),
    (
        "attribution",
        "筛选漏斗与单条移除",
        "筛选过程|零结果|放宽|没有命中|漏斗",
        "累计通过数受条件顺序影响。全部满足且无匹配时，单独移除某条规则可以试算它的影响。",
        "engine.cut / relaxations",
    ),
)


def terms(s):
    chunks = re.findall(r"[a-z0-9]+|[一-龥]+", s.lower())
    return Counter(x for w in chunks for x in ([w] if w.isascii() else [w[i : i + 2] for i in range(len(w) - 1)]))


@lru_cache(maxsize=1)
def index():
    vectors = [terms(title + title + note) for _, title, _, note, _ in PASSAGES]
    df = Counter(k for v in vectors for k in v)
    return vectors, df, sum(v.total() for v in vectors) / len(vectors)


def search(text, preferred=(), limit=4):
    vec, df, avg = index()
    query = terms(text)
    scored = []
    for (key, title, pattern, note, source), v in zip(PASSAGES, vec, strict=True):
        hit = re.search(pattern, text, re.I)
        common = query.keys() & v.keys()
        if not hit and key not in preferred and len(common) < 2:
            continue
        score = sum(
            math.log(1 + (len(vec) - df[k] + 0.5) / (df[k] + 0.5))
            * v[k]
            * 2.2
            / (v[k] + 1.2 * (0.25 + 0.75 * v.total() / avg))
            for k in common
        )
        score += 20 * bool(hit) + 10 * (key in preferred)
        scored.append((score, dict(key=key, title=title, note=note, source="AlphaLens · " + source, revision="2.0")))
    return [row for _, row in sorted(scored, key=lambda pair: -pair[0])[:limit]]
