import { ResearchLab, type Campaign, type RequestPlan } from './ResearchLab'
import { Help } from './Explain'
import { useEffect, useState } from 'react'
import {
  ArrowRight,
  FlaskConical,
  Play,
  BookOpen,
  Download,
} from 'lucide-react'
import { call, Strategy, Plan, Version, pct, download } from './types'
import { labels } from './Sources'
type Metric = { valid: number; picked: number; mean: number; hit: number }
export type LabHint = {
  options: Options
  interval: number
  count: number
  objective: string
  filtered: boolean
}
export type Options = {
  algorithm: string
  auto: boolean
  mine?: boolean
  affordable?: boolean
  split: number
  columns: number[]
  depth: number
  regularization: number
}
export type Experiment = {
  id: string
  job: Version
  options: Options
  state: string
  message: string
  created: string
  result?: {
    rolling?: {
      code: string
      campaign: string
      amendments?: string
      conclusion: string
      folds: number
    }
    mining?: {
      generated: number
      selected: string[]
      control: string[]
      comparison: Metric
      trials: {
        name: string
        reason: string
        ic: number
        stability: number
        redundancy: number
      }[]
    }
    artifact: {
      columns: number[]
      samples: number
      valid_from: string
      weights?: number[]
      importance?: number[]
    }
    dates: string[]
    train_start: string
    train_end: string
    maturity: string
    ic: number[]
    periods: { day: string; maturity: string; rank_ic: number | null }[]
    metrics: Metric
    baseline: Metric
  }
}
export type Registry = {
  campaigns?: Campaign[]
  items: Experiment[]
  names: string[]
  formulas: string[]
}
export const algorithm = (a: string) => (a === 'tree' ? '决策树' : '逻辑回归')
const initial: Options = {
  algorithm: 'logistic',
  columns: [0, 1, 2, 3, 4, 5, 6, 7, 8],
  auto: false,
  split: 70,
  depth: 4,
  regularization: 0.5,
}
type Current = {
  source: string
  asof: string
  snapshot: string
  strategy: Strategy
  plan: Plan
  name: string
  history: number
}
export function Laboratory({
  project,
  seed,
  onHint,
  job,
  registry,
  refresh,
  selected,
  select,
  apply,
  configure,
  days,
  version,
}: {
  seed?: { columns: number[]; name: string; question?: string }
  project: string
  onHint: (hint: LabHint | undefined) => void
  job: Current
  registry: Registry
  refresh: () => Promise<Registry>
  selected: string
  select: (s: string) => void
  apply: (item: Experiment) => void
  configure: () => void
  days: number
  version?: string
}) {
  const [goal, setGoal] = useState(
    seed?.question?.slice(0, 400) ||
      '检验量价因子组合能否提高样本外排序稳定性，检查因子衰减。',
  )
  const [campaign, chooseCampaign] = useState('')
  useEffect(() => chooseCampaign(''), [project])
  const [opt, options] = useState(
      seed?.columns.length ? { ...initial, columns: seed.columns } : initial,
    ),
    [scope, setScope] = useState(!!job.strategy.rules.length),
    [title, name] = useState(seed?.name || '量价排序实验'),
    [error, fail] = useState(''),
    [working, busy] = useState(false)
  const [horizon, interval] = useState(job.plan.interval),
    [objective, setObjective] = useState(job.strategy.objective || 'median'),
    [k, count] = useState(job.strategy.count)
  const [copy, restore] = useState<Version>(),
    [view, show] = useState(selected ? 'models' : 'train')
  useEffect(() => {
    onHint(
      view !== 'models' &&
        opt.columns.length > 0 &&
        horizon >= 2 &&
        horizon <= 120 &&
        Number.isInteger(horizon) &&
        k >= 1 &&
        k <= 50 &&
        Number.isInteger(k)
        ? {
            options: opt,
            interval: horizon,
            count: k,
            objective,
            filtered: scope,
          }
        : undefined,
    )
  }, [view, opt, horizon, k, objective, scope, onHint])
  const active = [...registry.items, ...(registry.campaigns ?? [])].find(
    (i) => i.state === 'running',
  )
  const current =
    registry.items.find((i) => i.id === selected) ?? registry.items[0]
  const conf = copy ?? job
  const n = Math.floor((days * opt.split) / 100)
  const valid = Math.floor((days - n - 2) / horizon)
  useEffect(() => {
    let alive = true,
      timer: number
    const check = async () => {
      try {
        const r = await refresh()
        if (
          alive &&
          [...r.items, ...(r.campaigns ?? [])].some(
            (x) => x.state === 'running',
          )
        )
          timer = window.setTimeout(check, 1200)
      } catch (e) {
        if (alive) fail((e as Error).message)
      }
    }
    void check()
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [selected, working])
  function clone(item: Experiment) {
    const c = item.job
    if (
      c.source !== job.source ||
      c.snapshot !== job.snapshot ||
      c.asof !== job.asof
    ) {
      fail('请先切换到实验使用的市场、行情快照与观察日。')
      return
    }
    restore(c)
    options(item.options)
    interval(c.plan.interval)
    count(c.strategy.count)
    setObjective(c.strategy.objective || 'median')
    name(c.name.slice(0, 44) + ' · 复验')
    setScope(!!c.strategy.rules.length)
    show('train')
    fail('')
    window.scrollTo(0, 0)
  }
  async function run(research?: RequestPlan) {
    fail('')
    busy(true)
    if (research) chooseCampaign('pending')
    try {
      const strategy = {
        ...conf.strategy,
        rank: 'volume',
        experiment: null,
        cases: [],
        rules: scope ? conf.strategy.rules : [],
        count: k,
        objective,
      }
      const payload = {
        source: job.source,
        snapshot: job.snapshot,
        asof: job.asof,
        name: title,
        history: conf.history,
        parent: copy?.parent ?? version,
        strategy,
        plan: { ...conf.plan, slots: k, interval: horizon },
      }
      const r = await call<{ id: string }>(
        research ? 'campaigns' : 'experiments',
        {
          research,
          project: research ? project : undefined,
          job: payload,
          options: opt,
          confirmed: true,
        },
      )
      if (research) {
        chooseCampaign(r.id)
      } else {
        select(r.id)
        show('models')
      }
      await refresh()
    } catch (e) {
      if (research) chooseCampaign('')
      fail((e as Error).message)
    } finally {
      busy(false)
    }
  }
  const result = current?.result
  const patch = (o: Partial<Options>) => options({ ...opt, ...o })
  return (
    <section className="intel lab">
      <div className="spread labTitle">
        <div>
          <div className="eyebrow">ALPHALENS　/　RESEARCH</div>
          <h1>机器学习工作台</h1>
        </div>
        <button onClick={configure}>
          {labels[job.source]} · {days} 日
        </button>
      </div>
      <div className="labTabs">
        {[
          ['train', '训练模型'],
          ['factors', '因子库'],
          ['research', 'Agent 自动研究'],
          ['models', '实验与模型 · ' + registry.items.length],
        ].map(([id, label]) => (
          <button
            key={id}
            aria-pressed={view === id}
            onClick={() => {
              show(id)
              if (id === 'models' && current) select(current.id)
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {error && (
        <p role="alert" className="warning">
          {error}
        </p>
      )}
      {active && (
        <div role="status" className="note spread">
          {active.job.name} · {active.message}
          <button
            onClick={async () => {
              try {
                await call('experiments/' + active.id + '/stop', {})
                await refresh()
              } catch (e) {
                fail((e as Error).message)
              }
            }}
          >
            停止训练
          </button>
        </div>
      )}
      {view === 'research' && (
        <ResearchLab
          opt={opt}
          days={days}
          horizon={horizon}
          k={k}
          objective={objective}
          rules={scope ? conf.strategy.rules.length : 0}
          records={(registry.campaigns ?? []).filter(
            (x) => (x.project || '') === project,
          )}
          current={campaign}
          select={chooseCampaign}
          start={run}
          edit={() => show('train')}
          open={(id) => {
            select(id)
            show('models')
            window.scrollTo(0, 0)
          }}
          goal={goal}
          setGoal={setGoal}
          disabled={
            !!active ||
            working ||
            !title.trim() ||
            !opt.columns.length ||
            !!(opt.mine && opt.columns.length < 2) ||
            !days ||
            horizon < 2 ||
            horizon > 120 ||
            k < 1 ||
            k > 50
          }
        />
      )}
      {view === 'train' && (
        <div className="labGrid">
          <div className="box">
            <div className="row">
              <FlaskConical />
              <h2>要预测什么？</h2>
            </div>
            <label>
              实验名称
              <input
                value={title}
                maxLength={50}
                onChange={(e) => name(e.target.value)}
              />
            </label>
            <div className="formGrid">
              <label>
                预测目标
                <select
                  value={objective}
                  onChange={(e) => setObjective(e.target.value)}
                >
                  <option value="median">跑赢同期中位数</option>
                  <option value="positive">成本后正收益</option>
                </select>
              </label>
              <label>
                持有期 · 交易日
                <input
                  type="number"
                  min={2}
                  max={120}
                  value={horizon}
                  onChange={(e) => interval(+e.target.value)}
                />
              </label>
              <label>
                每期选取 · 只
                <input
                  type="number"
                  min={1}
                  max={50}
                  value={k}
                  onChange={(e) => count(+e.target.value)}
                />
              </label>
              <label>
                样本范围
                <select
                  value={scope ? 'rules' : 'all'}
                  onChange={(e) => setScope(e.target.value === 'rules')}
                >
                  <option value="all">当前市场全部股票</option>
                  <option disabled={!conf.strategy.rules.length} value="rules">
                    {copy ? '复用实验' : '沿用当前'}条件 ·{' '}
                    {conf.strategy.rules.length} 条
                  </option>
                </select>
              </label>
            </div>
            <p className="muted">
              按历史当日重新筛选。案例、个人偏好和当前持仓不会作为训练标签。
              {copy && (
                <button
                  onClick={() => {
                    restore(undefined)
                    setScope(false)
                  }}
                >
                  取消复用
                </button>
              )}
            </p>
            <h3>
              算法与因子
              <Help label="训练与验证" />
            </h3>
            <div className="formGrid">
              <label>
                算法
                <select
                  value={opt.algorithm}
                  onChange={(e) => patch({ algorithm: e.target.value })}
                >
                  <option value="logistic">逻辑回归</option>
                  <option value="tree">决策树</option>
                </select>
              </label>
              <label>
                因子选择
                <select
                  value={opt.mine ? 'mine' : opt.auto ? 'auto' : 'manual'}
                  onChange={(e) =>
                    patch({
                      mine: e.target.value === 'mine',
                      auto: e.target.value === 'auto',
                    })
                  }
                >
                  <option value="manual">使用全部勾选项</option>
                  <option value="auto">按训练期相关性取前 4</option>
                  <option value="mine">自动挖掘新公式</option>
                </select>
              </label>
            </div>
            {opt.mine && (
              <p className="muted">
                至少勾选两项。只在训练期组合最多 96
                个新公式，去重后保留至多四项，再与基础因子模型对照。
              </p>
            )}
            <button onClick={() => show('factors')}>
              <BookOpen />
              选择因子 · {opt.columns.length} / {registry.names.length}
            </button>
            <details>
              <summary>模型参数与交易成本</summary>
              <label>
                <input
                  type="checkbox"
                  checked={!!opt.affordable}
                  onChange={(e) => patch({ affordable: e.target.checked })}
                />
                按信号日一手预算筛选
              </label>
              <p className="muted">
                按收盘价、每手股数、滑点和佣金估算是否能买入一手。次日开盘价变化可能导致无法成交。
              </p>
              {opt.algorithm === 'tree' ? (
                <label>
                  最大深度
                  <input
                    type="number"
                    min={2}
                    max={7}
                    value={opt.depth}
                    onChange={(e) => patch({ depth: +e.target.value })}
                  />
                </label>
              ) : (
                <label>
                  正则化参数 C
                  <input
                    type="number"
                    min={0.01}
                    max={10}
                    step={0.1}
                    value={opt.regularization}
                    onChange={(e) => patch({ regularization: +e.target.value })}
                  />
                </label>
              )}
              <p>
                使用当前计划，本金 {conf.plan.cash.toLocaleString()}{' '}
                {job.source === 'hk' ? '港元' : '元'}
                ，佣金、卖出税、滑点分别为万分之 {conf.plan.fee}、
                {conf.plan.tax}、{conf.plan.slip}，最低佣金 {conf.plan.floor}。
              </p>
            </details>
          </div>
          <aside className="box">
            <h2>按时间验证</h2>
            <p>截至 {job.asof}</p>
            <div className="timeBand">
              <span style={{ width: opt.split + '%' }}>训练 {opt.split}%</span>
              <span>{100 - opt.split}%</span>
            </div>
            <input
              type="range"
              aria-label="训练占比"
              min={50}
              max={85}
              step={5}
              value={opt.split}
              onChange={(e) => patch({ split: +e.target.value })}
            />
            <p>
              训练区间 {n} 日<br />
              留出验证 {days - n} 日<br />
              预计最多 {Math.max(0, valid)} 个验证批次
            </p>
            <p className="muted">
              只使用训练期内已到期的标签。模型固定后，与相同范围的量比排序对照。反复调参后请预留新的测试区间。
            </p>
            {valid < 2 && (
              <p className="warning">验证期过短，请减少训练占比或持有期。</p>
            )}
            <button
              className="primary"
              disabled={
                !!active ||
                working ||
                !title.trim() ||
                !opt.columns.length ||
                (opt.mine && opt.columns.length < 2) ||
                valid < 2 ||
                !days ||
                horizon < 2 ||
                horizon > 120 ||
                k < 1 ||
                k > 50
              }
              onClick={() => void run()}
            >
              <Play />
              确认并开始本机训练
            </button>
            <p className="muted">
              不调用大模型，不下载数据。训练结果保存在本机。
            </p>
            <button
              onClick={() => {
                show('research')
                window.scrollTo(0, 0)
              }}
            >
              让 Agent 设计多组对照
            </button>
          </aside>
        </div>
      )}
      {view === 'factors' && (
        <div className="box">
          <div className="spread">
            <h2>量价因子</h2>
            <button className="primary" onClick={() => show('train')}>
              返回训练 · 已选 {opt.columns.length} 项
            </button>
          </div>
          <p className="muted">
            基础与衍生因子使用观察日及此前数据。可先勾选候选项，再让系统按训练期平均
            Rank IC 的绝对值筛选。
          </p>
          <div className="factorCards">
            {registry.names.map((x, i) => (
              <label key={x}>
                <input
                  type="checkbox"
                  checked={opt.columns.includes(i)}
                  onChange={(e) =>
                    patch({
                      columns: e.target.checked
                        ? [...opt.columns, i]
                        : opt.columns.filter((k) => k !== i),
                    })
                  }
                />
                <span>
                  <strong>{x}</strong>
                  <br />
                  {registry.formulas[i]}
                </span>
              </label>
            ))}
          </div>
        </div>
      )}
      {view === 'models' && (
        <div className="box">
          <h2>本机实验记录</h2>
          {!current && <p>还没有实验。请先在训练模型中选择目标和数据。</p>}
          {current && (
            <>
              <div className="scroll">
                <table>
                  <thead>
                    <tr>
                      {[
                        '实验',
                        '市场',
                        '算法',
                        '持有期',
                        '验证命中率',
                        '量比对照',
                        '每笔均值',
                      ].map((x) => (
                        <th key={x}>{x}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {registry.items.map((x) => (
                      <tr key={x.id}>
                        <td>
                          <button
                            className={current.id === x.id ? 'activeExp' : ''}
                            onClick={() => select(x.id)}
                          >
                            {x.job.name} · {x.id.slice(-5)}
                          </button>
                        </td>
                        <td>{labels[x.job.source]}</td>
                        <td>{algorithm(x.options.algorithm)}</td>
                        <td>{x.job.plan.interval} 日</td>
                        <td>
                          {x.result ? pct(x.result.metrics.hit) : x.message}
                        </td>
                        <td>{x.result ? pct(x.result.baseline.hit) : '—'}</td>
                        <td>{x.result ? pct(x.result.metrics.mean) : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="muted">
                仅在相同数据、条件、交易计划和验证区间下比较。命中按各实验训练目标统计。
              </p>
              <div className="spread">
                <h3>
                  {current.job.name} · {current.message}
                </h3>
                <button onClick={() => clone(current)}>复用配置</button>
              </div>
              <p className="muted">
                {current.id} · {current.created.replace('T', ' ')} · 快照{' '}
                {current.job.snapshot} · {current.job.strategy.rules.length}{' '}
                条条件 ·{' '}
                {current.job.strategy.objective === 'positive'
                  ? '成本后盈利'
                  : '跑赢中位数'}
              </p>
              {current.options.affordable && (
                <p>
                  模型训练和选股均启用信号日一手预算筛选，按当前交易计划估算。
                </p>
              )}
              {result?.rolling && (
                <div className="p1Box">
                  <strong>{result.rolling.code} 组 · 固定模型</strong>
                  <p>{result.rolling.conclusion}</p>
                  {result.rolling.amendments && (
                    <p>{result.rolling.amendments}</p>
                  )}
                  <p>
                    以下指标和用于选股的模型仅对应最后一段。复用配置会重新进行单次训练。
                  </p>
                  <button
                    onClick={() => {
                      if (
                        !registry.campaigns?.some(
                          (c) =>
                            c.id === result.rolling!.campaign &&
                            (c.project || '') === project,
                        )
                      ) {
                        fail('请在原项目中查看完整研究记录。')
                        window.scrollTo(0, 0)
                        return
                      }
                      chooseCampaign(result.rolling!.campaign)
                      show('research')
                      window.scrollTo(0, 0)
                    }}
                  >
                    查看滚动验证与因子衰减
                  </button>
                </div>
              )}
              {result && (
                <>
                  <p>
                    训练信号 {result.train_start} 至 {result.train_end} ·
                    最后一批标签于 {result.maturity} 到期。验证从{' '}
                    {result.artifact.valid_from} 至 {current.job.asof}。
                  </p>
                  <div className="metrics">
                    <div>
                      训练样本<b>{result.artifact.samples.toLocaleString()}</b>
                    </div>
                    <div>
                      验证批次<b>{result.periods.length}</b>
                    </div>
                    <div>
                      可评 / 入选
                      <b>
                        {result.metrics.valid} / {result.metrics.picked}
                      </b>
                    </div>
                    <div>
                      命中率差
                      <b>
                        {(
                          (result.metrics.hit - result.baseline.hit) *
                          100
                        ).toFixed(1)}{' '}
                        个百分点
                      </b>
                    </div>
                  </div>
                  <p className="muted">
                    命中率和成本后均值仅统计可成交的到期样本。验证期短或覆盖不全时，表现可能失真。不能据此承诺未来收益。
                  </p>
                  {result.mining && (
                    <section className="p1Box">
                      <h3>新公式验证 · 共尝试 {result.mining.generated} 个</h3>
                      <p>同一验证区间 · 命中率 / 成本后平均收益 / 可评样本</p>
                      <p>
                        挖掘模型　{pct(result.metrics.hit)} /{' '}
                        {pct(result.metrics.mean)} / {result.metrics.valid} /{' '}
                        {result.metrics.picked}
                      </p>
                      <p>
                        基础因子　{pct(result.mining.comparison.hit)} /{' '}
                        {pct(result.mining.comparison.mean)} /{' '}
                        {result.mining.comparison.valid} /{' '}
                        {result.mining.comparison.picked}
                      </p>
                      <p className="muted">
                        对照模型使用相同算法与训练样本，按训练期平均秩相关的绝对值选前四项。两组持股和可评覆盖可能不同，反复筛选会增加过拟合风险。
                      </p>
                      <details>
                        <summary>入选公式与淘汰原因</summary>
                        <p>对照因子 · {result.mining.control.join('、')}</p>
                        <p>
                          按平均 Rank IC 绝对值 × 同向批次占比排名。同向不足 60%
                          或与已入选项的抽样相关系数绝对值达 0.90 时剔除。
                        </p>
                        <div className="p1List">
                          {result.mining.trials.map((x) => (
                            <p key={x.name}>
                              <b>{x.reason || '入选'}</b> · {x.name}
                              <br />
                              <small>
                                IC {x.ic.toFixed(3)} · 同向 {pct(x.stability)} ·
                                最高相关 {x.redundancy.toFixed(2)}
                              </small>
                            </p>
                          ))}
                        </div>
                      </details>
                    </section>
                  )}
                  <details>
                    <summary>因子贡献与分期验证</summary>
                    <p>
                      训练期平均 Rank IC
                      <Help label="Rank IC" /> ·{' '}
                      {result.artifact.weights ? '标准化系数' : '树的重要性'}
                    </p>
                    {result.mining?.selected.map((name, i) => (
                      <p key={name}>
                        {name} ·{' '}
                        {result
                          .mining!.trials.find((x) => x.name === name)
                          ?.ic.toFixed(3)}{' '}
                        /{' '}
                        {(result.artifact.weights ??
                          result.artifact.importance)![i].toFixed(3)}
                      </p>
                    ))}
                    {!result.mining &&
                      current.options.columns.map((c, i) => {
                        const idx = result.artifact.columns.indexOf(c)
                        return (
                          <div className="spread" key={c}>
                            <span>{registry.names[c]}</span>
                            <span>
                              {result.ic[i].toFixed(3)}　/　
                              {idx === -1
                                ? '未选'
                                : (result.artifact.weights ??
                                    result.artifact.importance)![idx].toFixed(
                                    3,
                                  )}
                            </span>
                          </div>
                        )
                      })}
                    {result.periods.map((x) => (
                      <p key={x.day}>
                        {x.day} → {x.maturity}　Rank IC{' '}
                        {x.rank_ic?.toFixed(3) ?? '—'}
                      </p>
                    ))}
                  </details>
                  <div className="row">
                    <button
                      onClick={() =>
                        download(
                          JSON.stringify(current, null, 2),
                          'experiment-' + current.id + '.json',
                        )
                      }
                    >
                      <Download />
                      导出实验
                    </button>
                    <button className="primary" onClick={() => apply(current)}>
                      用于选股与回测
                      <ArrowRight />
                    </button>
                  </div>
                </>
              )}
            </>
          )}
        </div>
      )}
    </section>
  )
}
