import { useEffect, useState } from 'react'
import { call, download, pct, type Version } from './types'
import { labels } from './Sources'
import type { Options } from './Laboratory'
import './researchLab.css'

export type RequestPlan = {
  goal: string
  folds: number
  iterations: number
  history: string
  use_model: boolean
  profile: string
}
type Measure = { valid: number; picked: number; hit: number; mean: number }
type Summary = Measure & {
  excluded?: {
    budget: number
    missing: number
    restricted: number
    other: number
  }
  baseline_valid?: number
  excess: number | null
  wins: number
  paired: number
}
type Factor = {
  name: string
  series: (number | null)[]
  n: number
  early: number | null
  recent: number | null
  status: string
}
type Arm = {
  offset?: number
  parent?: string
  code: string
  label: string
  error?: string
  caution?: string
  experiment?: string
  total?: Summary
  development?: Summary
  final?: Summary
  folds: {
    train_start: string
    train_end: string
    maturity: string
    start: string
    samples: number
    features: string[]
    metrics: Measure
    baseline: Measure
    periods: { day: string; maturity: string; rank_ic: number | null }[]
  }[]
}
export type Campaign = {
  project?: string
  id: string
  state: string
  message: string
  job: Version
  created: string
  calls: number
  tokens: number
  model: string
  research: RequestPlan
  options: Options
  report: {
    iterations?: Trial[]
    stop?: string
    compared_from?: string
    designer?: string
    hypothesis?: string
    arms?: Arm[]
    warnings?: string[]
    conclusion?: string
    candidate?: string | null
    schedule?: {
      start: string
      last: string
      maturity: string
      batches: number
    }[]
    decay?: { dates: { day: string; count: number }[]; factors: Factor[] }
    review?: { finding: string; limitation: string; next_test: string }
  }
}

const fmt = (v: number | null) => (v == null ? '—' : v.toFixed(3))
function FactorLine({ x }: { x: Factor }) {
  const width = 144 / x.series.length
  return (
    <div className="icFactor">
      <span>{x.name}</span>
      <svg viewBox="0 0 144 38" role="img" aria-label={x.name + ' 逐批秩相关'}>
        <path d="M0 19H144" stroke="#c3cddd" />
        {x.series.map((v, i) =>
          v === null ? null : (
            <rect
              key={i}
              x={width * i}
              width={Math.max(0.5, width * 0.8)}
              y={19 - Math.max(0, v * 19)}
              height={Math.max(0.6, Math.abs(v * 19))}
              fill={v >= 0 ? '#2863cd' : '#ad5d2d'}
            >
              <title>{fmt(v)}</title>
            </rect>
          ),
        )}
      </svg>
      <span>
        {fmt(x.early)} → {fmt(x.recent)}
        {x.n >= 3 && <small>各 {x.n} 批</small>}
      </span>
      <strong
        className={
          ['方向反转', '效力衰减'].includes(x.status) ? 'warning' : 'muted'
        }
      >
        {x.status}
      </strong>
    </div>
  )
}

type Difference = {
  passed: boolean
  verdict: string
  parent_valid?: number
  child_valid?: number
  excess_delta?: number
  hit_delta?: number
}
type Trial = {
  code: string
  parent: string
  change: string
  source: string
  cutoff: string
  start: string
  issues: string[]
  hypothesis: string
  risk: string
  first_check?: Difference
  comparison?: Difference
  validation?: Difference
}
function points(n: number) {
  return (n > 0 ? '+' : '') + (n * 100).toFixed(2) + ' 个百分点'
}
function Diff({ label, data }: { label: string; data?: Difference }) {
  if (!data) return null
  return (
    <div className="trialDelta">
      <span>{label}</span>
      <div>
        <strong>{data.verdict}</strong>
        {data.excess_delta !== undefined && (
          <p>
            可评笔数 {data.parent_valid} → {data.child_valid} · 平均超额变化{' '}
            {points(data.excess_delta)} · 命中率变化 {points(data.hit_delta!)}
          </p>
        )}
      </div>
    </div>
  )
}
function Iterations({ report }: { report: Campaign['report'] }) {
  return (
    <section className="trialLog">
      <h3>自主迭代记录</h3>
      {report.iterations?.map((t, i) => (
        <article key={t.code}>
          <div className="spread">
            <strong>
              第 {i + 1} 轮　{t.parent} → {t.code}　{t.change}
            </strong>
            <span className="muted">
              {t.source === 'model' ? '模型提议' : '本机提议'}
            </span>
          </div>
          <p>
            截至 {t.cutoff} · {t.issues.join('，')}
          </p>
          <p>{t.hypothesis}</p>
          <p className="muted">局限 · {t.risk}</p>
          <p className="muted">
            从 {t.start} 开始重训验证。以下差异均为改动组减原组。
          </p>
          {t.first_check &&
            (!t.comparison ||
              report.compared_from !== t.start ||
              JSON.stringify(t.first_check) !==
                JSON.stringify(t.comparison)) && (
              <Diff label="首段反馈" data={t.first_check} />
            )}
          <Diff label="共同开发段" data={t.comparison} />
          <Diff label="独立末段" data={t.validation} />
        </article>
      ))}
      {report.stop && <p className="muted">{report.stop}</p>}
    </section>
  )
}

function Report({
  item,
  open,
}: {
  item: Campaign
  open: (id: string) => void
}) {
  const [saved, save] = useState('')
  const [saving, wait] = useState(false)
  async function remember() {
    wait(true)
    try {
      await call('sessions/experiences/campaign/' + item.id, {
        project: item.project || '',
        confirmed: true,
      })
      save('已保存。可在同一项目与市场的多假设研究中手动引用。')
    } catch (e) {
      save((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const r = item.report
  const sorted = r.decay?.factors
    .slice()
    .sort(
      (a, b) =>
        Number(['方向反转', '效力衰减'].includes(b.status)) -
        Number(['方向反转', '效力衰减'].includes(a.status)),
    )
  return (
    <section className="box researchReport">
      <div className="spread">
        <h2>
          {item.job.name} · {item.message}
        </h2>
        <button
          onClick={() =>
            download(
              JSON.stringify(item, null, 2),
              'research-' + item.id + '.json',
            )
          }
        >
          导出研究记录
        </button>
      </div>
      {item.state === 'done' && (
        <div className="row">
          <button disabled={saving} onClick={remember}>
            保存实验摘要到经验库
          </button>
          {saved && <small role="status">{saved}</small>}
        </div>
      )}
      <p>{item.research.goal}</p>
      <p className="muted">
        {item.job.strategy.objective === 'positive'
          ? '成本后正收益'
          : '跑赢同期中位数'}{' '}
        ·{' '}
        {item.job.strategy.rules.length
          ? item.job.strategy.rules.length + ' 条筛选条件'
          : '全市场'}{' '}
        · {item.options.columns.length} 个输入因子 · 初始训练{' '}
        {item.options.split}% · 快照 {item.job.snapshot}
      </p>
      <p className="muted">
        {labels[item.job.source]} · 截至 {item.job.asof} ·{' '}
        {item.job.plan.interval} 日 · 每期 {item.job.strategy.count} 只 ·{' '}
        {item.research.history === 'fixed' ? '定长' : '扩展'}窗口 · {item.model}{' '}
        · {item.calls} 次调用 / {item.tokens} tokens
      </p>
      {r.conclusion && (
        <div className="resultNote">
          <strong>{r.conclusion}</strong>
          {r.warnings?.map((w) => (
            <p key={w}>{w}</p>
          ))}
        </div>
      )}
      {!r.conclusion &&
        r.warnings?.map((w) => (
          <p className="warning" key={w}>
            {w}
          </p>
        ))}
      {r.hypothesis && (
        <p>
          {r.designer === 'model' ? '模型设计' : '本机设计'} · {r.hypothesis}
        </p>
      )}
      {!!r.schedule?.length && (
        <div className="foldBand">
          {r.schedule.map((s, i) => (
            <div key={s.start}>
              <b>
                {i === r.schedule!.length - 1
                  ? '末段复验'
                  : '开发段 ' + (i + 1)}{' '}
                · {s.batches} 批
              </b>
              <br />
              {s.start} 至 {s.maturity}
            </div>
          ))}
        </div>
      )}
      {(!!r.iterations?.length || r.stop) && <Iterations report={r} />}
      {!!r.arms?.length && (
        <>
          <h3>按相同观察日对照</h3>
          {!!r.iterations?.length && r.compared_from && (
            <p className="muted">
              各组从 {r.compared_from}{' '}
              开始共同计分。更早的数据仅用于诊断与提出改动。改进组还须对原组提高平均超额，且可评笔数和覆盖率不得下降。预算筛选须增加可评笔数。
            </p>
          )}
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  {[
                    '组别',
                    '开发段超额',
                    '末段超额',
                    '共同期命中率',
                    '每笔净均值',
                    '可评 / 入选',
                    '胜过量比',
                  ].map((v) => (
                    <th key={v}>{v}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {r.arms.map((a) => (
                  <tr key={a.code}>
                    <td>
                      <b>{a.code}</b> · {a.label}
                    </td>
                    <td>{pct(a.development?.excess ?? null)}</td>
                    <td>{pct(a.final?.excess ?? null)}</td>
                    {a.total ? (
                      <>
                        <td>{pct(a.total.hit)}</td>
                        <td>{pct(a.total.mean)}</td>
                        <td>
                          {a.total.valid} / {a.total.picked}
                        </td>
                        <td>
                          {a.total.wins} / {a.total.paired} 批
                        </td>
                      </>
                    ) : (
                      <td colSpan={4}>{a.error || '尚未完成'}</td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted">
            超额为各可配对批次的平均净收益差，对比同日量比前列。每笔均值按有效样本计算，不等同于组合收益。
          </p>
          <details>
            <summary>如何锁定开发段候选？</summary>
            <p>
              所有开发批次均可与量比配对、可评覆盖至少 60%、有效样本至少 20
              笔，且过半批次胜出、平均超额为正，才按开发段平均超额排序。末段只做复验，不重新挑选。
            </p>
          </details>
          {r.arms.map((a) => (
            <article key={a.code}>
              <div className="spread">
                <strong>
                  {a.code} · {a.label}
                </strong>
                {a.experiment && (
                  <button onClick={() => open(a.experiment!)}>
                    查看 {a.code} 组末段模型
                  </button>
                )}
              </div>
              <p className="muted">
                {a.error ||
                  a.caution ||
                  (a.code === r.candidate ? '开发段锁定候选' : '')}
              </p>
              {a.total?.excluded && (
                <p className="muted">
                  同日量比可评 {a.total.baseline_valid} / {a.total.picked} 笔。
                  {a.total.valid < a.total.picked && (
                    <>
                      本组未评估的样本中，预算不足一手 {a.total.excluded.budget}{' '}
                      笔，交易受限 {a.total.excluded.restricted}{' '}
                      笔，缺少有效行情 {a.total.excluded.missing} 笔，其他{' '}
                      {a.total.excluded.other} 笔。
                    </>
                  )}
                </p>
              )}
              <details>
                <summary>分段训练与验证 · {a.folds.length} 段</summary>
                {a.folds.map((f, i) => (
                  <div key={f.start} className="windowRecord">
                    <b>
                      第 {i + 1 + (a.offset ?? 0)} 段 · {f.samples} 条训练样本
                    </b>
                    <p>
                      训练信号 {f.train_start} 至 {f.train_end}，最后标签{' '}
                      {f.maturity} 到期。验证始于 {f.start}。
                    </p>
                    <p>入选因子 · {f.features.join('、')}</p>
                    <p>
                      可评 {f.metrics.valid}/{f.metrics.picked} · 每笔{' '}
                      {pct(f.metrics.mean)} · 量比 {pct(f.baseline.mean)}
                    </p>
                    <p className="muted">
                      各批模型 Rank IC　
                      {f.periods
                        .map((x) => x.day + ' ' + fmt(x.rank_ic))
                        .join('　')}
                    </p>
                  </div>
                ))}
              </details>
            </article>
          ))}
        </>
      )}
      {r.decay && (
        <>
          <h3>因子效力变化</h3>
          <p className="muted">
            按时间从左到右展示验证期 Rank
            IC，蓝色为正，棕色为负。数值为早期与近期均值。方向反转和衰减仅作复核提示。
          </p>
          <div className="icList">
            {sorted?.map((x) => (
              <FactorLine key={x.name} x={x} />
            ))}
          </div>
          <details>
            <summary>样本与判断依据</summary>
            <p>
              每个因子至少 6 个有效批次，取首尾各半、每端至多 6
              批。早期均值绝对值低于 0.03
              时记为弱信号。沿早期方向，近期均值反向达到 0.02
              记为反转，低于早期强度的一半记为衰减。新公式从首次入选起计。缺失或样本不足不作判断。
            </p>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>日期</th>
                    <th>可评股数</th>
                    {sorted?.map((x) => (
                      <th key={x.name}>{x.name}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {r.decay.dates.map((day, i) => (
                    <tr key={day.day}>
                      <td>{day.day}</td>
                      <td>{day.count}</td>
                      {sorted?.map((x) => (
                        <td key={x.name}>{fmt(x.series[i])}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
      {r.review && (
        <div className="resultNote">
          <strong>{item.model} · 独立复核</strong>
          <p>{r.review.finding}</p>
          <p>{r.review.limitation}</p>
          <p>下一次实验建议 · {r.review.next_test}</p>
        </div>
      )}
    </section>
  )
}

export function ResearchLab({
  opt,
  days,
  horizon,
  k,
  objective,
  rules,
  records,
  current,
  select,
  goal,
  setGoal,
  start,
  disabled,
  edit,
  open,
}: {
  opt: Options
  days: number
  horizon: number
  k: number
  objective: string
  rules: number
  records: Campaign[]
  current: string
  select: (x: string) => void
  goal: string
  setGoal: (x: string) => void
  start: (plan: RequestPlan) => void
  disabled: boolean
  edit: () => void
  open: (id: string) => void
}) {
  const [iterations, limit] = useState(1)
  const [folds, split] = useState(3),
    [history, roll] = useState('expanding'),
    [remote, enable] = useState(false)
  const [cfg, config] = useState<{
    active: string
    configured: boolean
    model: string
    base_url: string
  }>()
  useEffect(() => {
    call<NonNullable<typeof cfg>>('connection')
      .then(config)
      .catch(() => config(undefined))
  }, [])
  const batches = Math.max(
    0,
    Math.floor(
      (days - Math.floor((days * opt.split) / 100) - folds) / (horizon + 1),
    ),
  )
  const maxFits =
    3 * folds + iterations * folds - (iterations * (iterations + 1)) / 2
  const item = current ? records.find((x) => x.id === current) : records[0]
  return (
    <div className="autoLab">
      <section className="box">
        <div className="spread">
          <h2>Agent 自动研究与迭代</h2>
          <button onClick={edit}>调整训练参数</button>
        </div>
        <p className="muted">
          A 组沿用当前设置，Agent 设计 B、C 两组。Agent
          会根据已到期结果诊断失败原因，每轮只改一项，从下一段验证，末段保留复验。
        </p>
        <div className="researchSetup">
          <label>
            研究问题
            <textarea
              maxLength={400}
              rows={3}
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
            />
          </label>
          <div className="formGrid">
            <label>
              验证分段
              <select
                value={folds}
                onChange={(e) => {
                  split(+e.target.value)
                  limit(Math.min(iterations, +e.target.value - 2))
                }}
              >
                {[3, 4, 5].map((x) => (
                  <option value={x} key={x}>
                    {x} 段
                  </option>
                ))}
              </select>
            </label>
            <label>
              训练窗口
              <select value={history} onChange={(e) => roll(e.target.value)}>
                <option value="expanding">扩展 · 纳入新样本</option>
                <option value="fixed">定长 · 淘汰旧样本</option>
              </select>
            </label>
          </div>
        </div>
        <label>
          自主迭代上限
          <select value={iterations} onChange={(e) => limit(+e.target.value)}>
            <option value={0}>关闭 · 仅原始三组</option>
            <option value={1}>最多 1 轮 · 增加 D 组</option>
            <option value={2} disabled={folds < 4}>
              最多 2 轮 · 需至少 4 段
            </option>
          </select>
        </label>
        {!!iterations && (
          <p className="muted">
            可以调整一手预算筛选、模型复杂度或因子选择。锁定本金、持有期、筛选规则和费用。不满足迭代条件时提前结束。
          </p>
        )}
        <p>
          当前设置 ·{' '}
          {objective === 'positive' ? '成本后正收益' : '跑赢同期中位数'} ·{' '}
          {horizon} 日 · 每期 {k} 只 ·{' '}
          {rules ? rules + ' 条筛选条件' : '全市场'} · {opt.columns.length}{' '}
          项输入 · 初始训练 {opt.split}%
        </p>
        <p className="muted">
          A 组 · {opt.algorithm === 'tree' ? '决策树' : '逻辑回归'} ·{' '}
          {opt.mine ? '挖掘新公式' : opt.auto ? '相关性筛选' : '全部勾选项'}
          {opt.affordable ? ' · 一手预算筛选' : ''}
          　预计 {batches} 个到期批次
        </p>
        <label>
          <input
            type="checkbox"
            checked={remote}
            disabled={!cfg?.configured}
            onChange={(e) => enable(e.target.checked)}
          />{' '}
          用 {cfg?.configured ? cfg.model : '大模型（请先配置）'} 设计并复核
        </label>
        {remote ? (
          <p className="muted">
            研究问题、训练设置与汇总结果会发往 {cfg?.base_url}。含重试最多{' '}
            {4 + iterations * 2}
            次，可能计费。失败时保留本机结果。
          </p>
        ) : (
          <p className="muted">
            使用本机对照设计。训练在本机执行，不会自动替换选股或模拟盘模型。
          </p>
        )}
        {batches < folds * 2 && (
          <p className="warning">
            至少需要 {folds * 2}{' '}
            个到期批次，请缩短持有期、降低初始训练占比或减少分段。
          </p>
        )}
        <button
          className="primary"
          disabled={disabled || batches < folds * 2 || !goal.trim()}
          onClick={() =>
            start({
              folds,
              history,
              goal,
              iterations,
              use_model: remote,
              profile: remote ? cfg?.active || '' : '',
            })
          }
        >
          确认并启动{iterations ? '最多 ' : ' '}
          {maxFits} 次滚动训练
        </button>
      </section>
      {item && (
        <>
          <div className="spread">
            <h2>研究记录</h2>
            <select
              aria-label="研究记录"
              value={item.id}
              onChange={(e) => select(e.target.value)}
            >
              {records.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.job.name} · {x.created.replace('T', ' ')} ·{' '}
                  {x.id.slice(-4)}
                </option>
              ))}
            </select>
          </div>
          <Report key={item.id} item={item} open={open} />
        </>
      )}
    </div>
  )
}
