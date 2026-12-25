import { type ReactNode, useState } from 'react'
import { BookOpen, FlaskConical, GitBranch } from 'lucide-react'
import { ResearchSummary, CaseDiscovery, type ResearchLog } from './Autonomy'
import { Rule, pct, type Example } from './types'
import { explain } from './phrasing'
import type { Reading } from './Intelligence'

export type Reference = {
  key: string
  title: string
  note: string
  source: string
  revision: string
}
type Trial = {
  net: number
  drawdown: number
  observed: number
  evaluated: number
  picked: number
  hit: number | null
  stopped: boolean
}
export type Option = {
  columns?: number[]
  id: string
  name: string
  rules: Rule[]
  vary: Rule[]
  issues: string[]
  warnings: string[]
  count?: number
  funnel?: number[]
  bottleneck?: number
  metrics?: Trial
  stress?: Trial
}
export type Study = {
  autonomy?: ResearchLog
  spec: {
    objective: string
    themes: string[]
    locked: Rule[]
    questions: string[]
    issues: string[]
    phrases: { quote: string; theme: string }[]
  }
  flags: string[]
  knowledge: Reference[]
  paths: Option[]
  start?: string
  end: string
  interval: number
  full: boolean
  columns: number[]
  audit?: {
    end?: string
    periods?: number
    factors?: { name: string; ic: number; column: number }[]
  }
  review?: { observation: string; uncertainty: string; next_question: string }
}
const themes: Record<string, string> = {
  base: '区间整理',
  start: '启动信号',
  volume: '成交量',
  cool: '涨幅限制',
  defense: '抗跌',
  value: '估值与回撤',
  trend: '趋势延续',
}
export function References({ items }: { items: Reference[] }) {
  if (!items.length) return null
  return (
    <details className="studyDocs">
      <summary>
        <BookOpen size={14} /> 研究口径与资料 · {items.length}
      </summary>
      {items.map((d) => (
        <div key={d.key}>
          <strong>{d.title}</strong>
          <p>{d.note}</p>
          <small>
            {d.source.startsWith('https://') ? (
              <a href={d.source} target="_blank" rel="noreferrer">
                {new URL(d.source).hostname} ↗
              </a>
            ) : (
              d.source
            )}{' '}
            · v{d.revision}
          </small>
        </div>
      ))}
    </details>
  )
}
export function adoption(a: Reading, p: Option): Reading {
  return {
    ...a,
    study: undefined,
    proposal: {
      rules: p.rules,
      join: 'all',
      notes: [
        '采用假设 ' + p.id + ' · ' + p.name,
        '其余阈值为可编辑的研究假设。',
        ...p.warnings,
      ],
      unresolved: [],
    },
  }
}
export function StudyView({
  data,
  source,
  adoptCases,
  fields,
  choose,
  research,
  quick,
}: {
  data: Study
  source: string
  adoptCases?: (items: Example[], option: Option) => void
  fields: Record<string, string>
  choose?: (o: Option, train: boolean) => void
  research?: () => void
  quick?: (o: Option) => ReactNode
}) {
  const { spec, paths, review } = data
  const [idx, set] = useState(0)
  const option = paths[idx] || paths[0]
  if (!option) return null
  const rules = (rs: Rule[]) => rs.map((r) => explain(r, fields)).join('，')
  return (
    <section className="studyBoard">
      <div className="studyTitle">
        <GitBranch />
        <strong>{data.full ? '多假设研究' : '你更接近哪种想法？'}</strong>
        <span>{data.end}</span>
      </div>
      <p>{spec.objective}</p>
      {spec.phrases.length > 0 && (
        <div className="studyPills">
          {spec.phrases.map((x, i) => (
            <span key={i}>
              {x.quote} → {themes[x.theme]}
            </span>
          ))}
        </div>
      )}
      {spec.locked.length > 0 && (
        <div className="held">固定条件 · {rules(spec.locked)}</div>
      )}
      {spec.issues.map((x) => (
        <p className="warning" key={x}>
          {x}
        </p>
      ))}
      {spec.themes.includes('base') && (
        <p className="muted">量价数据无法确认吸筹意图。以下阈值均可修改。</p>
      )}
      {data.autonomy && (
        <ResearchSummary
          log={data.autonomy}
          select={(id) => set(paths.findIndex((x) => x.id === id))}
        />
      )}
      {data.start && (
        <p className="muted">
          {data.autonomy?.validation && '冻结后验证 · '}
          {data.start} 至 {data.end} · 每 {data.interval} 个交易日调仓
        </p>
      )}
      {!spec.issues.length && (
        <>
          <p className="muted">选择一列查看完整规则。横线表示没有可评数据。</p>
          <div className="researchTable">
            <div
              className={'studyMatrix' + (paths.length > 3 ? ' expanded' : '')}
              style={{
                gridTemplateColumns:
                  'minmax(65px,1fr) repeat(' + paths.length + ',minmax(0,1fr))',
              }}
            >
              <span>方案</span>
              {paths.map((x, i) => (
                <button
                  key={x.id}
                  aria-pressed={idx === i}
                  onClick={() => set(i)}
                >
                  <b>{x.id}</b>
                  {x.name}
                </button>
              ))}
              {[
                ['当日命中', ...paths.map((x) => x.count ?? '—')],
                ...(data.full
                  ? [
                      [
                        '有效批次',
                        ...paths.map((x) => x.metrics?.observed ?? '—'),
                      ],
                      [
                        '可评笔数',
                        ...paths.map((x) =>
                          x.metrics
                            ? x.metrics.evaluated + '/' + x.metrics.picked
                            : '—',
                        ),
                      ],
                      [
                        '命中率',
                        ...paths.map((x) =>
                          x.metrics?.hit == null ? '—' : pct(x.metrics.hit),
                        ),
                      ],
                      [
                        '净收益',
                        ...paths.map((x) =>
                          x.metrics?.evaluated ? pct(x.metrics.net) : '—',
                        ),
                      ],
                      [
                        '最大回撤',
                        ...paths.map((x) =>
                          x.metrics?.evaluated ? pct(x.metrics.drawdown) : '—',
                        ),
                      ],
                      [
                        '成本加倍',
                        ...paths.map((x) =>
                          x.stress?.evaluated ? pct(x.stress.net) : '—',
                        ),
                      ],
                    ]
                  : []),
              ].flatMap((line) =>
                line.map((x, i) => (
                  <span
                    key={line[0] + '-' + i}
                    className={i === idx + 1 ? 'selectedCol' : ''}
                  >
                    {x}
                  </span>
                )),
              )}
            </div>
          </div>
          {data.full && (
            <small>
              命中率为各有效批次中跑赢同期中位数的比例均值。成本加倍一行显示压力测试净收益。
            </small>
          )}
          <div className="studyDetail">
            <strong>
              {option.id} · {option.name}
            </strong>
            <p>{rules(option.vary) || '按原条件计算'}</p>
            <details>
              <summary>全部 {option.rules.length} 条规则与筛选过程</summary>
              {option.rules.map((x, i) => (
                <p key={i}>
                  {i + 1}. {explain(x, fields)}{' '}
                  {option.bottleneck === i ? ' · 过滤最多' : ''}
                </p>
              ))}
              {option.funnel && (
                <small>
                  逐条保留 {option.funnel.join(' → ')} 只，另按排序字段过滤。
                </small>
              )}
            </details>
            {!!data.audit?.factors?.length && !!option.columns?.length && (
              <details>
                <summary>相关因子 · 历史 Rank IC</summary>
                <p>
                  截至 {data.audit.end} 的 {data.audit.periods}{' '}
                  个截面，比较因子库标准窗口与后续净收益的秩相关。使用全股票池，各期等权。此处不按得分调参。
                </p>
                {data.audit.factors
                  .filter((f) => option.columns?.includes(f.column))
                  .map((f) => (
                    <p key={f.column}>
                      {f.name}　{f.ic.toFixed(3)}
                    </p>
                  ))}
              </details>
            )}
            {option.issues.map((x) => (
              <p className="warning" key={x}>
                {x}
              </p>
            ))}
            {option.warnings.map((x) => (
              <p key={x} className="muted">
                {x}
              </p>
            ))}
            {data.autonomy && (
              <CaseDiscovery
                source={source}
                log={data.autonomy}
                adopt={
                  adoptCases && !option.issues.length
                    ? (items) => adoptCases(items, option)
                    : undefined
                }
              />
            )}
            {!option.issues.length && quick?.(option)}
            {choose && !option.issues.length && (
              <div className="row">
                <button
                  className="primary"
                  onClick={() => choose(option, false)}
                >
                  采用方案 {option.id}
                </button>
                <button onClick={() => choose(option, true)}>
                  <FlaskConical size={15} />
                  带入训练
                </button>
              </div>
            )}
          </div>
          {research && (
            <button onClick={research}>用研究模式比较历史表现 →</button>
          )}
        </>
      )}
      {!!spec.questions.length && (
        <details>
          <summary>可进一步澄清的问题</summary>
          {spec.questions.map((q, i) => (
            <p key={i}>{q}</p>
          ))}
        </details>
      )}
      {review && (
        <div className="studyReview">
          <strong>独立复核</strong>
          <p>{review.observation}</p>
          <p>{review.uncertainty}</p>
          <p>{review.next_question}</p>
        </div>
      )}
      {data.flags.map((x) => (
        <p className="muted" key={x}>
          {x}
        </p>
      ))}
      <References items={data.knowledge} />
    </section>
  )
}
