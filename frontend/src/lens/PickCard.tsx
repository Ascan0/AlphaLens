import { useContext, useEffect, useState } from 'react'
import { type Strategy, type Quote, type Rule, type Plan, call } from './types'
import { WorkActions } from './Stock'
import { Help, scoreText } from './Explain'
import { explain } from './phrasing'
const explanations: Record<string, string> = {
  range: '振幅',
  return: '区间涨幅',
  high: '收盘位置',
  ma: '均线比值',
  draw: '回撤幅度',
  volume: '量比',
  vol: '波动率',
  strength: '相对强度',
  pe: '市盈率',
  roe: '净资产收益率',
  cap: '市值（亿）',
  turnover_rate: '换手率',
  rsi: 'RSI',
}
type Preview = {
  codes: string[]
  coverage: number
  top: Quote[]
  relax?: { index: number; count: number }[]
}
type Job = {
  source: string
  asof: string
  snapshot: string
  name: string
  request: string
  strategy: Strategy
  plan: Plan
}
export function PickCard({
  job,
  rules,
  join,
  text,
  fields,
  title,
}: {
  job: Job
  rules: Rule[]
  join: string
  text: string
  fields: Record<string, string>
  title: string
}) {
  const actions = useContext(WorkActions)!
  const [rank, sort] = useState(job.strategy.rank)
  const [count, limit] = useState(job.strategy.count)
  const [edits, setEdits] = useState<Rule[]>(rules)
  const [result, set] = useState<Preview & { payload: string }>(),
    [error, fail] = useState('')
  const strategy = { ...job.strategy, join, rank, count, rules: edits }
  const payload = JSON.stringify({
    ...job,
    strategy,
    plan: { ...job.plan, slots: count },
  })
  useEffect(() => {
    let live = true
    set(undefined)
    fail('')
    const timer = setTimeout(
      () =>
        call<Preview>('preview', JSON.parse(payload))
          .then((r) => {
            if (live) set({ ...r, payload })
          })
          .catch((e) => {
            if (live) fail(e.message)
          }),
      280,
    )
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [payload])
  if (!actions) return null
  return (
    <div className="pickCard">
      <div className="spread">
        <h3>选股条件与候选预览</h3>
        <span className="muted">
          {job.asof} · {join === 'all' ? '全部满足' : '任一满足'}
        </span>
      </div>
      <div className="row rulePills">
        {edits.map((r, i) => (
          <label key={i}>
            {explain(r, fields)}
            {explanations[r.metric] && <Help label={explanations[r.metric]} />}
            <input
              title="修改阈值"
              aria-label={'阈值 ' + (i + 1)}
              type="number"
              step="any"
              value={r.value}
              onChange={(e) =>
                setEdits(
                  edits.map((v, j) =>
                    i === j ? { ...v, value: +e.target.value } : v,
                  ),
                )
              }
            />
          </label>
        ))}
      </div>
      <div className="row">
        {!strategy.cases.length && !strategy.experiment ? (
          <select
            aria-label="选股排序"
            value={rank}
            onChange={(e) => sort(e.target.value)}
          >
            <option value="volume">放量优先</option>
            <option value="vol">低波动优先</option>
            <option value="strength">相对强度</option>
            <option value="return">20 日涨幅</option>
            {job.strategy.rank === 'model' && (
              <option value="model">滚动模型</option>
            )}
          </select>
        ) : (
          <span>{strategy.experiment ? '固定模型' : '历史案例'}</span>
        )}
        <Help label="分数" text={scoreText(strategy)} />
        <label>
          取前{' '}
          <select
            aria-label="选股数量"
            value={count}
            onChange={(e) => limit(+e.target.value)}
          >
            {[...new Set([5, 10, 20, 30, 50, job.strategy.count])]
              .sort((a, b) => a - b)
              .map((n) => (
                <option key={n}>{n}</option>
              ))}
          </select>{' '}
          只
        </label>
        <Help label="持仓数量" />
        <button
          className="plain"
          onClick={() => {
            setEdits(rules)
            sort(job.strategy.rank)
            limit(job.strategy.count)
          }}
        >
          重置
        </button>
      </div>
      {error ? (
        <p className="warning">{error}</p>
      ) : !result || result.payload !== payload ? (
        <p className="muted">计算候选名单…</p>
      ) : (
        <>
          <p>
            匹配 <b>{result.codes.length}</b> 只 · 可计算 {result.coverage} 只{' '}
            <Help label="筛选过程" />
          </p>
          {!!result.top.length ? (
            <div className="row shortlist">
              {result.top.map((x) => (
                <button
                  key={x.code}
                  onClick={() =>
                    actions.open({
                      source: job.source,
                      code: x.code,
                      day: job.asof,
                      quote: x,
                      strategy,
                    })
                  }
                >
                  {x.name || x.code}
                  <small>
                    {x.price.toFixed(2)} · 分 {x.score.toFixed(3)}
                  </small>
                </button>
              ))}
            </div>
          ) : (
            <div className="noHits">
              <p>暂无匹配。可以调整上方阈值，或继续描述要放宽的条件。</p>
              {!!result.relax?.length &&
                (result.relax[0].count ? (
                  <>
                    <p className="muted">
                      每次只去掉一条的试算结果。点击可在卡片内预览，重置可恢复原方案。
                    </p>
                    {result.relax
                      .slice(0, 3)
                      .filter((x) => x.count > 0)
                      .map(({ index, count }) => (
                        <button
                          key={index}
                          onClick={() =>
                            setEdits(edits.filter((_, i) => i !== index))
                          }
                        >
                          试着去掉「{explain(edits[index], fields)}」 · 匹配{' '}
                          {count} 只
                        </button>
                      ))}
                  </>
                ) : (
                  <p className="muted">
                    分别去掉任意一条后仍无匹配，请检查组合条件和排序所需的数据。
                  </p>
                ))}
            </div>
          )}
          <div className="row">
            <button
              className="primary"
              onClick={() => actions.run(strategy, title, text, 1)}
            >
              确认选股并保存
            </button>
            {!!result.top.length && (
              <button onClick={() => actions.run(strategy, title, text, 2)}>
                保存并去回测
              </button>
            )}
          </div>
          <p className="muted">
            仅预览前 {result.top.length}{' '}
            只，点击查看个股。卡片内的修改需保存后才能带入工作台。
          </p>
        </>
      )}
    </div>
  )
}
