import { useEffect, useState } from 'react'
import {
  Account,
  Strategy,
  Plan,
  Rule,
  Scan,
  Library,
  Dataset,
  Version,
  Report,
  call,
  download,
  Quote,
} from './types'
import { Paper, Results, modes } from './Views'
import './lens.css'

const idea = '找横盘很久、最近放量、还没大涨的股票，不要已经突破的。'
const preset: Strategy = {
  rules: [
    { metric: 'range', op: '<=', value: 25, days: 60 },
    { metric: 'volume', op: '>=', value: 1.5, days: 20 },
    { metric: 'return', op: '<', value: 10, days: 10 },
    { metric: 'high', op: '<=', value: 1, days: 20 },
  ],
  join: 'all',
  count: 10,
  rank: 'volume',
  match: 'mean',
  penalty: 0.5,
  cases: [],
}
const defaults: Plan = {
  cash: 100000,
  fee: 3,
  slip: 5,
  tax: 5,
  floor: 5,
  interval: 20,
  stop: 0,
}
const planLabels = {
  cash: '虚拟本金 · 元',
  interval: '调仓间隔 · 交易日',
  fee: '佣金 · 万分之',
  tax: '卖出税 · 万分之',
  slip: '单边滑点 · 万分之',
  floor: '最低佣金 · 元',
  stop: '暂停回撤 % · 0 关闭',
}
const rankLabels = {
  volume: '放量优先',
  strength: '相对强度',
  vol: '低波动优先',
  return: '20 日涨幅',
  model: '逻辑回归 · 滚动训练',
}
const tabs = ['策略条件', '候选股票', '历史对照', '模拟账户']
const last = (a: string[]) => a[a.length - 1] || ''
const init = { versions: [], accounts: [], model: false, fields: {} }
const empty = { dates: [], codes: [], snapshot: '' }
function Spark({ q }: { q: Quote }) {
  const lo = Math.min(...q.curve),
    max = Math.max(...q.curve)
  return (
    <svg
      width="94"
      height="29"
      viewBox="0 0 94 29"
      aria-label="近 21 日收盘走势"
    >
      <polyline
        fill="none"
        stroke={q.curve[0] < q.price ? '#be6044' : '#088274'}
        strokeWidth="1.7"
        points={q.curve
          .map(
            (v, i) => i * 4.6 + ',' + (26 - ((v - lo) / (max - lo || 1)) * 23),
          )
          .join(' ')}
      />
    </svg>
  )
}
export function Workspace({ open }: { open: (s: string) => void }) {
  const [source, sourceSet] = useState('demo'),
    [ds, setDs] = useState<Dataset>(empty)
  const [lib, setLib] = useState<Library>(init),
    [busy, setBusy] = useState(''),
    [error, fail] = useState('')
  const [when, dateSet] = useState(''),
    [s, setS] = useState<Strategy>(preset),
    [p, setP] = useState<Plan>(defaults)
  const [text, input] = useState(idea),
    [log, saveLog] = useState<string[]>([]),
    [llm, useLLM] = useState(false)
  const [name, title] = useState('低位整理与放量'),
    [history, period] = useState(240)
  const [notes, tell] = useState<string[]>([]),
    [unknown, ask] = useState<string[]>([])
  const [tab, show] = useState(0),
    [past, setPast] = useState<Strategy[]>([])
  const [analysis, diagnosis] = useState<{
    findings: string[]
    hypothesis: string
    change: string
  }>()
  const [saved, select] = useState<Version>(),
    [scan, display] = useState<Scan>(),
    [report, review] = useState<Report>()
  const [parent, fork] = useState<string>(),
    [page, turn] = useState(0),
    [exclude, excluded] = useState(false)
  const [mode, choose] = useState('review'),
    [account, focus] = useState(''),
    [detail, inspect] = useState('')
  const [caseDay, setCaseDay] = useState(''),
    [ticker, stock] = useState(''),
    [consent, authorize] = useState(false)
  const [nonce, renew] = useState(() => crypto.randomUUID())
  const [pref, remember] = useState<string>(
    () => localStorage.getItem('lens-pref') || '',
  )
  const [modify, edit] = useState(false)
  const lock = async (label: string, fn: () => Promise<void>) => {
    if (busy) return
    fail('')
    setBusy(label)
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      setBusy('')
    }
  }
  const reload = async () => {
    const v = await call<Library>('library')
    setLib(v)
    return v
  }
  const loadData = async (src: string) => {
    const v = await call<Dataset>('data?source=' + src)
    sourceSet(src)
    setDs(v)
    dateSet(last(v.dates))
    setCaseDay(v.dates[Math.max(0, v.dates.length - 260)])
    stock(v.codes[0])
  }
  useEffect(() => {
    const refreshModel = () => {
      if (window.location.hash === '#lens')
        void reload().catch((e) => fail(e.message))
    }
    window.addEventListener('hashchange', refreshModel)
    void lock('载入工作台', async () => {
      await reload()
      await loadData('demo')
    })
    return () => window.removeEventListener('hashchange', refreshModel)
  }, [])
  function resetResult() {
    select(undefined)
    diagnosis(undefined)
    display(undefined)
    review(undefined)
    turn(0)
    excluded(false)
    inspect('')
    authorize(false)
    renew(crypto.randomUUID())
    show(0)
  }
  function change(obj: Partial<Strategy>) {
    setPast([...past.slice(-20), s])
    setS({ ...s, ...obj })
    resetResult()
  }
  function row(i: number, q: Partial<Rule>) {
    change({ rules: s.rules.map((r, j) => (j === i ? { ...r, ...q } : r)) })
  }
  function clear() {
    setS({ ...preset, rules: [] })
    setP(defaults)
    setPast([])
    fork(undefined)
    tell([])
    ask([])
    saveLog([])
    input('')
    title('未命名策略')
    resetResult()
    edit(false)
    dateSet(last(ds.dates))
  }
  async function restore(v: Version) {
    await loadData(v.source)
    const r = await call<{ result: Scan; report?: Report }>('run/' + v.id)
    resetResult()
    display(r.result)
    review(r.report)
    select(v)
    fork(v.id)
    setS(v.strategy)
    dateSet(v.asof)
    title(v.name)
    setP(v.plan)
    period(v.history)
    setPast([])
    saveLog(v.request ? [v.request] : [])
    input('')
    tell([])
    ask([])
    edit(true)
    show(1)
  }
  async function propose() {
    if (
      saved &&
      /^(看看|帮我|运行|开始|去|查看)?(历史)?(回测|模拟盘|模拟交易|选股结果|候选股票)[一下。！]*$/.test(
        text.trim(),
      )
    ) {
      show(text.includes('模拟') ? 3 : text.includes('回测') ? 2 : 1)
      input('')
      return
    }
    if (
      modify &&
      /不设上限|不要上限/.test(text) &&
      unknown.some((x) => x.includes('上限'))
    ) {
      ask(unknown.filter((x) => !x.includes('上限')))
      input('')
      saveLog([...log, text])
      return
    }
    const res = await call<{
      rules: Rule[]
      notes: string[]
      unresolved: string[]
      join: string
    }>('interpret', {
      text,
      current: modify ? s : { ...s, rules: [] },
      use_model: llm,
    })
    tell(res.notes)
    ask(res.unresolved)
    if (res.rules.length) {
      change({ rules: res.rules, join: res.join })
      edit(true)
      saveLog([...(modify ? log : []), text])
      input('')
    } else show(0)
  }
  const job = {
    name,
    history,
    source,
    asof: when,
    snapshot: ds.snapshot,
    strategy: s,
    plan: { ...p, slots: s.count },
    parent,
    request: (log.length ? log.join('\n') : text === idea ? idea : '').slice(
      -5000,
    ),
  }
  async function screen() {
    const res = await call<{ version: Version; result: Scan }>('screen', job)
    resetResult()
    select(res.version)
    fork(res.version.id)
    display(res.result)
    show(1)
    setLib({ ...lib, versions: [res.version, ...lib.versions] })
  }
  const d = lib.accounts.find((a) => a.id === account) || lib.accounts[0]
  function update(a: Account) {
    diagnosis(undefined)
    focus(a.id)
    setLib({
      ...lib,
      accounts: [a, ...lib.accounts.filter((x) => x.id !== a.id)],
    })
  }
  const label = (r: Rule) =>
    (['range', 'ma', 'return', 'draw'].includes(r.metric)
      ? r.days + ' 日 '
      : '') + (lib.fields[r.metric] || r.metric)
  const rows = scan ? (exclude ? scan.excluded : scan.matches) : []
  function example(code: string, day: string, like: boolean) {
    change({
      cases: [
        ...s.cases.filter((c) => c.day !== day || c.code !== code),
        { code, day, like },
      ],
      rank: s.rank === 'model' ? 'volume' : s.rank,
    })
  }
  function exportPy(v: Version) {
    const cfg = JSON.stringify(
      JSON.stringify({ strategy: v.strategy, plan: v.plan }),
    )
    download(
      '"""在 AlphaLens 根目录运行 .venv/bin/python strategy.py quotes.csv"""\nimport json,sys\nimport pandas as pd\nfrom src.lens.engine import select\nconfig=json.loads(' +
        cfg +
        ')\nframe=pd.read_csv(sys.argv[1], dtype={"code":str})\nframe=frame[frame.date <= "' +
        v.asof +
        '"]\nprint(json.dumps(select(frame, **config), ensure_ascii=False))\n',
      'strategy.py',
    )
  }
  return (
    <div className="lens">
      <header>
        <div className="brand">
          <svg width="33" height="33" viewBox="0 0 32 32">
            <rect width="32" height="32" rx="10" fill="#0b786d" />
            <path
              d="M6 23 15 8 25 23M14 19h8"
              stroke="white"
              strokeWidth="2.7"
              fill="none"
            />
          </svg>
          AlphaLens
        </div>
        <div className="row">
          <button onClick={() => open('agent')}>分析工具 ↗</button>
          <button onClick={() => open('settings')}>模型设置</button>
          <button onClick={clear}>＋ 新建策略</button>
        </div>
      </header>
      <div className="body">
        <div className="spread hero">
          <div>
            <div className="muted">
              策略研究工作台　/　{saved ? '已保存 ' + saved.id : '可编辑草稿'}
            </div>
            <input
              aria-label="策略名称"
              value={name}
              onChange={(e) => {
                title(e.target.value)
                resetResult()
              }}
            />
          </div>
          <div className="row">
            <select
              aria-label="历史版本"
              value={saved?.id || ''}
              onChange={(e) => {
                const v = lib.versions.find((v) => v.id === e.target.value)
                if (v) void lock('载入版本', () => restore(v))
              }}
            >
              <option value="">历史版本 ({lib.versions.length})</option>
              {lib.versions.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name} / {v.id}
                </option>
              ))}
            </select>
            <select
              aria-label="数据源"
              value={source}
              onChange={(e) =>
                void lock('切换数据', async () => {
                  await loadData(e.target.value)
                  change({ cases: [] })
                })
              }
            >
              <option value="demo">合成演示 · 非真实行情</option>
              <option value="local">本地日线库</option>
            </select>
            <input
              aria-label="观察日"
              type="date"
              value={when}
              max={last(ds.dates)}
              onChange={(e) => {
                dateSet(e.target.value)
                resetResult()
              }}
            />
          </div>
        </div>
        {error && (
          <div role="alert" className="warning">
            {error}
          </div>
        )}
        {busy && (
          <div role="status" className="loading">
            {busy}…
          </div>
        )}
        <div
          className="columns"
          ref={(el) => {
            if (el) el.inert = !!busy
          }}
        >
          <aside>
            <div className="box">
              <div className="spread">
                <h2>描述你的想法</h2>
                <span className="tag">{llm ? '大模型' : '本地规则'}</span>
              </div>
              <p className="muted">
                先把想法转成可核对的条件。未知的部分留给你决定。
              </p>
              {log.length > 0 && (
                <details>
                  <summary>最近的要求 · {log.length}</summary>
                  <p style={{ whiteSpace: 'pre-line' }}>{log.join('\n')}</p>
                </details>
              )}
              <textarea
                value={text}
                onChange={(e) => input(e.target.value)}
                placeholder="例如，只把横盘窗口改为 90 日…"
              />
              <div className="row">
                {['温和放量', '相对抗跌', '跌不下去'].map((q) => (
                  <button key={q} onClick={() => input(q)}>
                    {q}
                  </button>
                ))}
              </div>
              <div className="spread">
                <label>
                  <input
                    type="checkbox"
                    checked={modify}
                    onChange={(e) => edit(e.target.checked)}
                  />{' '}
                  修改当前条件
                </label>
                <label title="在模型设置中配置">
                  <input
                    type="checkbox"
                    checked={llm}
                    disabled={!lib.model}
                    onChange={(e) => useLLM(e.target.checked)}
                  />{' '}
                  使用大模型
                </label>
              </div>
              <button
                className="primary wide"
                disabled={!text.trim() || !!busy}
                onClick={() => lock('理解意图', propose)}
              >
                生成条件 →
              </button>
              {notes.map((n, i) => (
                <p key={i} className="muted">
                  {n}
                </p>
              ))}
              {unknown.map((n, i) => (
                <div className="warning" key={i}>
                  {n}
                  {n.includes('抗跌') && (
                    <button
                      onClick={() => {
                        change({
                          rules: [
                            ...s.rules.filter(
                              (r) =>
                                r.metric !==
                                (n.includes('启动') ? 'volume' : 'vol'),
                            ),
                            { metric: 'strength', op: '>', value: 0, days: 20 },
                          ],
                        })
                        ask(unknown.filter((_, j) => j !== i))
                      }}
                    >
                      改用相对强度
                    </button>
                  )}
                  <button
                    onClick={() => ask(unknown.filter((_, j) => j !== i))}
                  >
                    接受当前草稿，舍弃未解析项
                  </button>
                </div>
              ))}
              {!lib.model && (
                <p className="muted">
                  未连接大模型。本地仅识别部分短语，复杂要求请拆分或手工编辑。
                </p>
              )}
            </div>
            <div className="box">
              <div className="spread">
                <h2>历史案例</h2>
                <span className="tag">{s.cases.length} 个</span>
              </div>
              <p className="muted">
                比较观察日前 21 日量价路径及强度。加入正例后在合规候选内重排。
              </p>
              <div className="row">
                <input
                  aria-label="案例代码"
                  list="codes"
                  value={ticker}
                  onChange={(e) => stock(e.target.value)}
                  style={{ width: 98 }}
                />
                <datalist id="codes">
                  {ds.codes.map((k) => (
                    <option key={k}>{k}</option>
                  ))}
                </datalist>
                <input
                  aria-label="案例日期"
                  type="date"
                  value={caseDay}
                  max={when}
                  onChange={(e) => setCaseDay(e.target.value)}
                />
              </div>
              <div className="row">
                <button onClick={() => example(ticker, caseDay, true)}>
                  ＋ 正例
                </button>
                <button onClick={() => example(ticker, caseDay, false)}>
                  − 反例
                </button>
              </div>
              {s.cases.map((c, i) => (
                <div key={i} className="spread">
                  <span>
                    {c.like ? '喜欢' : '排除'}　{c.code}　{c.day}
                  </span>
                  <button
                    onClick={() =>
                      change({ cases: s.cases.filter((_, j) => j !== i) })
                    }
                  >
                    移除
                  </button>
                </div>
              ))}
              {s.cases.length > 0 && (
                <div className="row">
                  <select
                    value={s.match}
                    onChange={(e) => change({ match: e.target.value })}
                  >
                    <option value="mean">共同点</option>
                    <option value="best">最相似</option>
                  </select>
                  <label>
                    走势权重{' '}
                    <input
                      type="number"
                      min="0"
                      max="1"
                      step=".05"
                      value={s.shape_weight ?? 0.55}
                      onChange={(e) =>
                        change({ shape_weight: +e.target.value })
                      }
                    />
                  </label>
                  <label>
                    反例权重{' '}
                    <input
                      type="number"
                      step=".1"
                      min="0"
                      max="2"
                      value={s.penalty}
                      onChange={(e) => change({ penalty: +e.target.value })}
                    />
                  </label>
                </div>
              )}
            </div>
          </aside>
          <main className="box">
            <nav>
              {tabs.map((n, i) => (
                <button
                  className={tab === i ? 'here' : ''}
                  key={i}
                  onClick={() => show(i)}
                >
                  {n}
                </button>
              ))}
            </nav>
            {tab === 0 && (
              <>
                <div className="spread">
                  <h2>
                    筛选条件 <small>{s.rules.length}</small>
                  </h2>
                  <div className="row">
                    <button
                      disabled={!past.length}
                      onClick={() => {
                        setS(past[past.length - 1])
                        setPast(past.slice(0, -1))
                        resetResult()
                      }}
                    >
                      撤销
                    </button>
                    <select
                      value={s.join}
                      onChange={(e) => change({ join: e.target.value })}
                    >
                      <option value="all">全部满足</option>
                      <option value="any">任一满足</option>
                    </select>
                  </div>
                </div>
                {s.rules.map((r, i) => (
                  <div className="rule" key={i}>
                    <select
                      aria-label="指标"
                      value={r.metric}
                      onChange={(e) => row(i, { metric: e.target.value })}
                    >
                      {Object.entries(lib.fields).map(([k, n]) => (
                        <option key={k} value={k}>
                          {n}
                        </option>
                      ))}
                    </select>
                    {['range', 'return', 'ma', 'draw'].includes(r.metric) ? (
                      <label>
                        <input
                          aria-label="交易日窗口"
                          type="number"
                          value={r.days}
                          onChange={(e) => row(i, { days: +e.target.value })}
                        />{' '}
                        日
                      </label>
                    ) : (
                      <span className="muted">固定口径</span>
                    )}
                    <select
                      aria-label="运算符"
                      value={r.op}
                      onChange={(e) => row(i, { op: e.target.value })}
                    >
                      {['<=', '<', '=', '>=', '>'].map((k) => (
                        <option key={k}>{k}</option>
                      ))}
                    </select>
                    <input
                      aria-label="指标阈值"
                      type="number"
                      step="any"
                      value={r.value}
                      onChange={(e) => row(i, { value: +e.target.value })}
                    />
                    <button
                      aria-label="删除条件"
                      onClick={() =>
                        change({ rules: s.rules.filter((_, j) => i !== j) })
                      }
                    >
                      ×
                    </button>
                  </div>
                ))}
                <div className="spread">
                  <button
                    onClick={() =>
                      change({
                        rules: [
                          ...s.rules,
                          { metric: 'close', op: '>', value: 0, days: 20 },
                        ],
                      })
                    }
                  >
                    ＋ 添加条件
                  </button>
                  <button
                    onClick={() => {
                      change(preset)
                      input(idea)
                      ask([])
                      tell([])
                    }}
                  >
                    恢复示例
                  </button>
                </div>
                <p className="muted">
                  振幅用最高价除以最低价减一。前高不含今天。相对强度以样本市场涨幅中位数为参照。百分比按百分值输入。
                </p>
                <details>
                  <summary>我的默认偏好</summary>
                  <p className="muted">
                    仅在本浏览器保存筛选条件与排序权重。不会记住资金、账户或案例；载入前可撤销编辑。
                  </p>
                  <div className="row">
                    <button
                      onClick={() => {
                        const next = JSON.stringify({ ...s, cases: [] })
                        localStorage.setItem('lens-pref', next)
                        remember(next)
                        tell(['当前条件已记住'])
                      }}
                    >
                      记住当前条件
                    </button>
                    <button
                      disabled={!pref}
                      onClick={() =>
                        change({ ...JSON.parse(pref), cases: s.cases })
                      }
                    >
                      载入偏好
                    </button>
                    <button
                      disabled={!pref}
                      onClick={() => {
                        localStorage.removeItem('lens-pref')
                        remember('')
                      }}
                    >
                      忘记偏好
                    </button>
                  </div>
                </details>
                <h3>候选排序与组合计划</h3>
                <div className="settings">
                  <label>
                    排序方式
                    <select
                      value={s.rank}
                      onChange={(e) => change({ rank: e.target.value })}
                    >
                      {Object.entries(rankLabels).map(([k, v]) => (
                        <option key={k} value={k}>
                          {v}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    最多持有 / 只
                    <input
                      type="number"
                      value={s.count}
                      onChange={(e) => change({ count: +e.target.value })}
                    />
                  </label>
                  <label>
                    回测交易日
                    <input
                      type="number"
                      value={history}
                      onChange={(e) => {
                        period(+e.target.value)
                        resetResult()
                      }}
                    />
                  </label>
                  {(['cash', 'interval', 'stop'] as const).map((k) => (
                    <label key={k}>
                      {planLabels[k]}
                      <input
                        type="number"
                        value={p[k]}
                        onChange={(e) => {
                          setP({ ...p, [k]: +e.target.value })
                          resetResult()
                        }}
                      />
                    </label>
                  ))}
                </div>
                <details>
                  <summary>费用与撮合假设</summary>
                  <div className="settings">
                    {(['fee', 'tax', 'slip', 'floor'] as const).map((k) => (
                      <label key={k}>
                        {planLabels[k]}
                        <input
                          type="number"
                          value={p[k]}
                          onChange={(e) => {
                            setP({ ...p, [k]: +e.target.value })
                            resetResult()
                          }}
                        />
                      </label>
                    ))}
                  </div>
                  <p>
                    收盘计算等权目标，次日开盘按 100
                    股取整交易。限价优先采用行情字段，否则按上游板块规则近似。未成交不补单。
                  </p>
                </details>
                <div className="spread">
                  <span className="muted">
                    {ds.codes.length} 只样本 · {when} 收盘
                  </span>
                  <button
                    className="primary"
                    disabled={!!busy || !!unknown.length || !ds.codes.length}
                    onClick={() => lock('执行筛选', screen)}
                  >
                    确认条件并选股 →
                  </button>
                </div>
              </>
            )}
            {(tab === 1 || tab === 2) && !saved && (
              <div className="note">
                先确认条件并选股，生成可追溯的版本。{' '}
                <button onClick={() => show(0)}>返回条件</button>
              </div>
            )}
            {tab === 1 && saved && scan && (
              <>
                <div className="spread">
                  <h2>命中 {scan.matches.length} 只</h2>
                  <div className="row">
                    <button onClick={() => exportPy(saved)}>导出 Python</button>
                    <button
                      onClick={() =>
                        download(
                          JSON.stringify(saved, null, 2),
                          'strategy.json',
                        )
                      }
                    >
                      JSON
                    </button>
                    <button onClick={() => show(2)} className="primary">
                      去回测 →
                    </button>
                  </div>
                </div>
                <p className="note">
                  股票池 {scan.total}　可计算及逐层剩余{' '}
                  {scan.funnel.join(' → ')}　必需字段缺失{' '}
                  {scan.total - scan.funnel[0]} 只。
                </p>
                <p className="muted">
                  {s.cases.length
                    ? '案例相似度'
                    : scan.trained
                      ? '模型排序 · 训练样本 ' + scan.trained
                      : rankLabels[s.rank as keyof typeof rankLabels]}
                  ，分数不代表上涨概率。点击股票查看依据。版本快照{' '}
                  {saved.snapshot}
                </p>
                <div className="row">
                  <button
                    onClick={() => {
                      excluded(!exclude)
                      turn(0)
                    }}
                  >
                    {exclude ? '返回命中' : '查看排除样例'}
                  </button>
                  <button
                    onClick={() =>
                      download(JSON.stringify(scan.matches), 'matches.json')
                    }
                  >
                    导出全部命中
                  </button>
                </div>
                {!!scan.pair?.length && (
                  <details>
                    <summary>校准偏好 · 哪组特征更重要？</summary>
                    <p className="muted">
                      从前 30
                      名中选出两种打分方式分歧较大的候选。选择后将对应维度的权重增加
                      0.1，重新确认选股即可比较。若都不符合，可在下表标注反例。
                    </p>
                    <div className="row">
                      {scan.pair.map((q, i) => (
                        <button
                          key={q.code}
                          onClick={() =>
                            change({
                              shape_weight: Math.min(
                                1,
                                Math.max(
                                  0,
                                  Math.round(
                                    ((s.shape_weight ?? 0.55) +
                                      (i ? -0.1 : 0.1)) *
                                      100,
                                  ) / 100,
                                ),
                              ),
                            })
                          }
                        >
                          <Spark q={q} />
                          {q.code} · {i ? '更重指标' : '更重走势'}
                        </button>
                      ))}
                    </div>
                  </details>
                )}
                {!rows.length ? (
                  <p className="note">
                    没有符合项。可回到条件页核对阈值或查看排除样例。
                  </p>
                ) : (
                  <>
                    <div className="scroll">
                      <table>
                        <thead>
                          <tr>
                            <th>序号</th>
                            <th>代码</th>
                            <th>近 21 日</th>
                            <th>收盘</th>
                            <th>分数</th>
                            <th>反馈</th>
                          </tr>
                        </thead>
                        <tbody>
                          {rows.slice(page * 10, page * 10 + 10).map((q, i) => (
                            <QuoteRow
                              key={q.code}
                              {...{
                                q,
                                example,
                                when,
                                detail,
                                inspect,
                                s,
                                label,
                              }}
                              n={i + 1 + page * 10}
                            />
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <div className="spread">
                      <button disabled={!page} onClick={() => turn(page - 1)}>
                        上一页
                      </button>
                      <span>
                        {page + 1} / {Math.ceil(rows.length / 10)}
                      </span>
                      <button
                        disabled={page * 10 + 10 >= rows.length}
                        onClick={() => turn(page + 1)}
                      >
                        下一页
                      </button>
                    </div>
                  </>
                )}
              </>
            )}
            {tab === 2 && saved && (
              <>
                <div className="spread">
                  <h2>历史回放</h2>
                  <button
                    disabled={!!busy}
                    className="primary"
                    onClick={() =>
                      lock('按历史时点逐期计算', async () =>
                        review(
                          await call<Report>('backtest', { version: saved.id }),
                        ),
                      )
                    }
                  >
                    {report ? '重跑回测' : '确认计划并回测'}
                  </button>
                </div>
                <p>
                  {p.cash.toLocaleString()} 元 · 最多 {s.count} 只 · 每{' '}
                  {p.interval} 日等权调仓 · 最近至多 {history} 个交易日
                </p>
                <p className="muted">
                  次日开盘模拟成交，佣金、卖出税和滑点分别为万分之 {p.fee}、
                  {p.tax} 和 {p.slip}，最低佣金 {p.floor}{' '}
                  元。案例回测从最后一个案例日期开始。
                </p>
                {report && <Results data={report} />}
                {report && (
                  <details>
                    <summary>AI 复盘与新假设</summary>
                    <p>
                      仅发送规则、回测指标和同版虚拟账户汇总。不会发送代码清单、持仓明细或资金余额。新建议只填入输入框。
                    </p>
                    <button
                      disabled={!lib.model || !!busy}
                      onClick={() =>
                        lock('复盘中', async () =>
                          diagnosis(
                            await call('diagnosis', { version: saved.id }),
                          ),
                        )
                      }
                    >
                      {lib.model ? '发送汇总并生成复盘' : '需先配置模型'}
                    </button>
                    {analysis && (
                      <>
                        <p>{analysis.findings.join(' ')}</p>
                        <p>待验证假设　{analysis.hypothesis}</p>
                        <p>{analysis.change}</p>
                        <button
                          onClick={() => {
                            input(analysis.change)
                            edit(true)
                            show(0)
                          }}
                        >
                          作为新草稿提问
                        </button>
                      </>
                    )}
                  </details>
                )}
                <button onClick={() => show(3)}>选择模拟模式 →</button>
              </>
            )}
            {tab === 3 && (
              <>
                {saved && (
                  <details open={!d}>
                    <summary>用当前版本新建模拟账户</summary>
                    <p>
                      {saved.name}　{p.cash.toLocaleString()} 元　{saved.asof}
                      　最多 {s.count} 只，每 {p.interval} 日调仓
                    </p>
                    <p className="muted">
                      新账户只使用虚拟资金。仅最新快照可启动，不继承回测仓位。自动模式按计划提交，无需逐笔审批。本地自动账户在服务运行且日线已更新时每分钟检查一次。演示账户手动推进日期。
                    </p>
                    <div className="row">
                      <select
                        value={mode}
                        onChange={(e) => {
                          choose(e.target.value)
                          authorize(false)
                        }}
                      >
                        {Object.entries(modes).map(([k, v]) => (
                          <option key={k} value={k}>
                            {v}
                          </option>
                        ))}
                      </select>
                      <label>
                        <input
                          type="checkbox"
                          checked={consent}
                          onChange={(e) => authorize(e.target.checked)}
                        />{' '}
                        确认此计划和模拟模式
                      </label>
                      <button
                        className="primary"
                        disabled={!consent || !!busy}
                        onClick={() =>
                          lock('生成模拟计划', async () => {
                            update(
                              await call<Account>('start', {
                                version: saved.id,
                                mode,
                                confirmed: true,
                                nonce,
                              }),
                            )
                            renew(crypto.randomUUID())
                            authorize(false)
                          })
                        }
                      >
                        启动模拟
                      </button>
                    </div>
                  </details>
                )}
                {!saved && !d && (
                  <p className="note">尚未创建模拟账户，请先确认条件并选股。</p>
                )}
                {d && (
                  <>
                    <div className="row">
                      <select
                        aria-label="切换账户"
                        value={d.id}
                        onChange={(e) => focus(e.target.value)}
                      >
                        {lib.accounts.map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.name} / {a.id.slice(-6)}
                          </option>
                        ))}
                      </select>
                      <button
                        onClick={() =>
                          lock('同步账户', async () => {
                            await reload()
                          })
                        }
                      >
                        刷新
                      </button>
                    </div>
                    <Paper
                      key={d.id}
                      account={d}
                      disabled={!!busy}
                      version={lib.versions.find((v) => v.id === d.version)!}
                      action={(r) =>
                        lock('更新虚拟账户', async () =>
                          update(
                            await call<Account>('account', {
                              id: d.id,
                              rev: d.rev,
                              ...r,
                            }),
                          ),
                        )
                      }
                    />
                  </>
                )}
              </>
            )}
          </main>
        </div>
        <footer>
          AlphaLens　基于 Stock Analyzer　/　研究与模拟用途　/　
          {source === 'demo'
            ? '合成样本只用于测试流程'
            : '按导入数据计算，注意历史股票池及复权口径'}
        </footer>
      </div>
    </div>
  )
}
function QuoteRow({
  q,
  example,
  when,
  detail,
  inspect,
  s,
  label,
  n,
}: {
  q: Quote
  example: (c: string, d: string, l: boolean) => void
  when: string
  detail: string
  inspect: (s: string) => void
  s: Strategy
  label: (r: Rule) => string
  n: number
}) {
  return (
    <>
      <tr>
        <td>{n}</td>
        <td>
          <button onClick={() => inspect(detail === q.code ? '' : q.code)}>
            {q.code} ⌄
          </button>
        </td>
        <td>
          <Spark q={q} />
        </td>
        <td>{q.price ?? '—'}</td>
        <td>{q.score?.toFixed(3) ?? '—'}</td>
        <td>
          <button onClick={() => example(q.code, when, true)}>像</button>{' '}
          <button onClick={() => example(q.code, when, false)}>不像</button>
        </td>
      </tr>
      {detail === q.code && (
        <tr>
          <td colSpan={6}>
            {s.rules.map((r, i) => (
              <p key={i}>
                {q.values[i] === null
                  ? '未知'
                  : q.failed.includes(i)
                    ? '未满足'
                    : '符合'}
                　{label(r)} {r.op} {r.value}　实际 {q.values[i] ?? '缺失'}
              </p>
            ))}
          </td>
        </tr>
      )}
    </>
  )
}
