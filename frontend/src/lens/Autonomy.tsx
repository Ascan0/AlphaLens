import { useContext } from 'react'
import { WorkActions } from './Stock'
import { pct, type Example } from './types'
import { Help } from './Explain'
import './autonomy.css'

type Metric = {
  observed?: number
  evaluated?: number
  net?: number
  drawdown?: number
  stopped?: boolean
}
type Discovery = Example & {
  name?: string
  exit: string
  net: number
  median: number
  path: string
}
export type ResearchLog = {
  start?: string
  end?: string
  validation?: string
  stop: string
  excluded?: string[]
  metrics?: Record<string, Metric>
  costs?: Record<string, Metric>
  cases?: {
    sampled?: number
    similarity?: number
    weight?: number
    examples?: Discovery[]
  }
  roles: {
    agent: string
    parents: string[]
    checks: string[]
    actions: string[]
    question: string
    mode: string
    caution: string
    stop: string
    refs: string[]
  }[]
  rounds: {
    id: string
    parent: string
    hypothesis: string
    mode: string
    change: string
    delta?: number | null
    validation_delta?: number | null
    improved: boolean
  }[]
}
const via = (s: string) =>
  s === 'model'
    ? '模型判断'
    : s === 'fallback'
      ? '模型回复不可用，已用本机规则'
      : '本机判断'
const delta = (x?: number | null) =>
  x == null
    ? '无法比较'
    : (x > 0 ? '+' : '') + (x * 100).toFixed(2) + ' 个百分点'

export function ResearchSummary({
  log,
  select,
}: {
  log: ResearchLog
  select: (id: string) => void
}) {
  if (!log.validation)
    return (
      <p className="warning">
        自主迭代已停止 · {log.stop} 以下如有试算，均为常规研究。
      </p>
    )
  return (
    <div className="researchLog">
      <div className="researchStats">
        <strong>自主迭代 · {log.rounds.length} 轮</strong>
        <Help
          label="迭代标准"
          text="探索期每轮只修改一个非固定阈值。双倍成本净收益需上升，常规回撤不扩大、可评笔数保留至少 80%、至少 3 个可评批次，且两种成本下都未暂停。验证期另列相对原方案的双倍成本净收益变化。"
        />
        <span>
          探索 {log.start} — {log.end}
        </span>
      </div>
      {log.rounds.map((round) => (
        <div className="researchAttempt" key={round.id}>
          <button onClick={() => select(round.id)}>
            {round.parent} → {round.id}
          </button>
          <div>
            <strong>{round.change}</strong>
            <p>
              双倍成本净收益变化 · 探索 {delta(round.delta)} · 验证{' '}
              {delta(round.validation_delta)}
            </p>
            <details>
              <summary>
                {round.improved ? '符合探索标准' : '未通过探索标准'} · 查看假设
              </summary>
              <p>{round.hypothesis}</p>
              <small>{via(round.mode)}</small>
            </details>
          </div>
        </div>
      ))}
      <p>{log.stop}</p>
      {log.excluded?.map((reason) => (
        <p key={reason}>未进入探索 · {reason}</p>
      ))}
      <details>
        <summary>
          探索期原始结果与 {log.roles.length} 位研究员的交接记录
        </summary>
        {Object.entries(log.metrics || {}).map(([id, m]) => (
          <p key={id}>
            <b>{id}</b> · {m.observed ?? 0} 批 · {m.evaluated ?? 0} 笔 · 净收益{' '}
            {pct(m.net ?? null)} · 回撤 {pct(m.drawdown ?? null)} · 成本加倍{' '}
            {pct(log.costs?.[id]?.net ?? null)}
          </p>
        ))}
        {log.roles.map((r) => (
          <details className="researchRole" key={r.agent}>
            <summary>
              {r.agent} · {r.actions.join(' → ') || '初查'} · {r.stop}
            </summary>
            <small>
              {via(r.mode)}
              {r.parents.length ? ' · 接收自 ' + r.parents.join('、') : ''}
            </small>
            <p>待核对问题 · {r.question}</p>
            {r.checks.map((x, i) => (
              <p key={i}>
                {i === 0 ? '初查' : '补查'} · {x}
              </p>
            ))}
            <p>交接提醒 · {r.caution}</p>
            <small>依据 · {r.refs.join('、')}</small>
          </details>
        ))}
      </details>
    </div>
  )
}

export function CaseDiscovery({
  log,
  source,
  adopt,
}: {
  log: ResearchLog
  source: string
  adopt?: (examples: Example[]) => void
}) {
  const actions = useContext(WorkActions)
  const pair = log.cases?.examples
  if (!log.validation) return null
  if (!pair?.length)
    return <p className="muted">探索期没有可对照的跨日期正反例，未补造样本。</p>
  return (
    <details className="caseDiscovery">
      <summary>
        历史正反例 · 从 {log.cases?.sampled} 个到期信号中发现 · 相似度{' '}
        {pct(log.cases?.similarity ?? null)}
      </summary>
      <p>
        从原始方案的入选记录中找出走势相近、后续表现不同的样本。形态权重{' '}
        {pct(log.cases?.weight ?? null)}
        ，其余为量价特征。以同期中位数区分正反例。
      </p>
      {pair.map((x) => (
        <div className="researchAttempt" key={x.code}>
          <button
            onClick={() => actions?.open({ code: x.code, day: x.day, source })}
          >
            {x.name || x.code}
          </button>
          <div>
            {x.like ? '正例' : '反例'} · {x.path} · {x.day} 信号 → {x.exit} 退出
            <p>
              成本后 {pct(x.net)} · 同期中位数 {pct(x.median)}
            </p>
          </div>
        </div>
      ))}
      {adopt && (
        <button
          onClick={() =>
            adopt(
              pair.map(({ code, day, like, known_on }) => ({
                code,
                day,
                like,
                known_on,
              })),
            )
          }
        >
          将正反例带入选股
        </button>
      )}
      <p className="muted">
        案例从 {log.validation}{' '}
        起才可用于回测。加入后会改变排序，需要重新验证。固定模型和案例排序需分开研究。
      </p>
    </details>
  )
}
