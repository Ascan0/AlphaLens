import { Tracking, useTracking, type Tracker } from './Tracking'
import { Help, scoreText } from './Explain'
import { ManualDesk, PracticeStart } from './Practice'
import { StockDetail, WorkActions, type SymbolRef } from './Stock'
import './trading.css'
import { PaperReview, Monitor, useWatches } from './Monitoring'
import { Option, adoption } from './Study'
import {
  Conversation,
  MemoryControl,
  freshContext,
  Reading,
} from './Intelligence'
import { Connection } from './Connections'
import { Laboratory, Registry, Experiment, LabHint } from './Laboratory'
import './intelligence.css'
import { Sources, labels } from './Sources'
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
import { Directory, ProjectPage, useProjects } from './Projects'
import './projects.css'

import { explain } from './phrasing'
import { CaseChart, Forward, VersionSwitch } from './Research'
import {
  FlaskConical,
  BrainCircuit,
  ArrowRight,
  ArrowUpRight,
  Bookmark,
  ChartCandlestick,
  Check,
  ChevronRight,
  CircleHelp,
  PanelLeft,
  Database,
  FolderOpen,
  History,
  ListFilter,
  Plus,
  Search,
  Settings2,
  SlidersHorizontal,
  Sparkles,
  Star,
  Wallet,
  X,
} from 'lucide-react'
import { Landscape, Mark, MiniChart } from './Landscape'
import { SignalResults } from './Views'
import { Signals, pct } from './types'

const ideas = [
  [
    '横盘后放量',
    '长时间横盘，最近放量，还没突破。',
    '找横盘很久、最近放量、还没大涨的股票，不要已经突破的。',
  ],
  [
    '站稳均线',
    '价格在 20 日均线上方，波动较小。',
    '站上20日均线，波动率小于2%',
  ],
  [
    '逆势抗跌',
    '强于市场中位数，10 日涨幅不超过 8%。',
    '相对抗跌，10日涨幅不超过8%',
  ],
]
type Draft = {
  s: Strategy
  p: Plan
  history: number
  name: string
  when: string
  source: string
  notes: string[]
  unknown: string[]
  log: string[]
  text: string
  parent?: string
}
type Starred = {
  code: string
  id: string
  source: string
  price: number
  date: string
}
function readLocal<T>(k: string, fallback: T): T {
  try {
    return JSON.parse(localStorage.getItem('alpha-' + k) || 'null') ?? fallback
  } catch {
    return fallback
  }
}
function persist(k: string, x: unknown) {
  localStorage.setItem('alpha-' + k, JSON.stringify(x))
}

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
const tabs = ['确认条件', '查看候选', '历史验证', '模拟交易']
const last = (a: string[]) => a[a.length - 1] || ''
const init = { versions: [], accounts: [], model: false, fields: {} }
const empty = { dates: [], codes: [], snapshot: '' }
function Spark({ q }: { q: Quote }) {
  if (q.curve.some((x) => x == null)) return <span>数据不全</span>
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
  const [context, setContext] = useState(freshContext)
  const [hint, setHint] = useState<LabHint>()
  const library = useProjects()
  const [fromChat, returnChat] = useState(false)
  useEffect(() => {
    if (
      library.ready &&
      context.scope === 'project' &&
      context.project !== library.project?.name
    ) {
      setContext(freshContext())
      suggest('')
    }
  }, [library.ready, library.pid, library.project?.name])
  const [labSeed, setLabSeed] = useState<{
    name: string
    columns: number[]
    question?: string
  }>()
  const [assistant, desk] = useState(false)
  const [suggestion, suggest] = useState('')
  const [registry, setRegistry] = useState<Registry>({
    items: [],
    names: [],
    formulas: [],
  })
  const [selected, setSelected] = useState('')
  const [returnTab, back] = useState(-1)
  const refreshLab = async () => {
    const r = await call<Registry>('experiments')
    setRegistry(r)
    return r
  }
  const [source, sourceSet] = useState('demo'),
    [ds, setDs] = useState<Dataset>(empty)
  const [lib, setLib] = useState<Library>(init),
    [busy, setBusy] = useState(''),
    [error, fail] = useState('')
  const [when, dateSet] = useState(''),
    [s, setS] = useState<Strategy>({ ...preset, rules: [] }),
    [p, setP] = useState<Plan>(defaults)
  const [text, input] = useState(''),
    [log, saveLog] = useState<string[]>([]),
    [llm, useLLM] = useState(false)
  const [name, title] = useState('新选股策略'),
    [history, period] = useState(240)
  const [notes, tell] = useState<string[]>([]),
    [unknown, ask] = useState<string[]>([])
  const [tab, setTab] = useState(-1),
    [past, setPast] = useState<Strategy[]>([])
  const [analysis, diagnosis] = useState<{
    findings: string[]
    hypothesis: string
    change: string
  }>()
  const [saved, select] = useState<Version>(),
    [scan, display] = useState<Scan>(),
    [report, review] = useState<Report>()
  const tracking = useTracking(tab, saved?.id)
  const [parent, fork] = useState<string>(),
    [page, turn] = useState(0),
    [exclude, excluded] = useState(false)
  const [mode, choose] = useState('review'),
    [account, focus] = useState('')
  const [instrument, inspect] = useState<SymbolRef>()
  const watches = useWatches()
  const [monitorSeed, setMonitorSeed] = useState('')
  const [readAlert, markRead] = useState(
    () => localStorage.getItem('alpha-watch-read') || '',
  )
  const lastAlert =
    watches.items
      .flatMap((x) => x.alerts.map((a) => a.time))
      .sort()
      .at(-1) || ''
  useEffect(() => {
    if (tab === 5 && lastAlert > readAlert) {
      markRead(lastAlert)
      localStorage.setItem('alpha-watch-read', lastAlert)
    }
  }, [tab, readAlert, lastAlert])
  const [ticket, prepareTrade] = useState<SymbolRef>()
  const [caseDay, setCaseDay] = useState(''),
    [ticker, stock] = useState(''),
    [consent, authorize] = useState(false)
  const [nonce, renew] = useState(() => crypto.randomUUID())
  const [pref, remember] = useState<string>(
    () => localStorage.getItem('lens-pref') || '',
  )
  const [modify, edit] = useState(false)
  const [draft, setDraft] = useState<Draft | undefined>(() =>
    readLocal('draft', undefined),
  )
  const [stars, setStars] = useState<Starred[]>(() => readLocal('stars', []))
  const [shadow, mirror] = useState(false),
    [daily, subscribe] = useState(false)
  const [signals, study] = useState<Signals>(),
    [stress, setStress] = useState<Report>()
  const [caseOpen, casesOpen] = useState(false),
    [advanced, expand] = useState(false)
  const [help, guide] = useState(false),
    [query, search] = useState('')
  const [options, compare] = useState<{ a: string[]; b: string[] }>()
  const [previous, setPrevious] = useState<Scan>()
  const [stage, setStage] = useState(0)
  const [intent, objective] = useState('')
  const [status, toast] = useState('')
  const [replan, editPlan] = useState<{ plan: Plan; days: number }>()
  const [checking, preview] = useState<number>()
  function show(n: number) {
    library.drawer(false)
    if (n !== 9) library.inspect('')
    if (n !== 8) library.memory('')
    desk(false)
    if (n !== 7) setLabSeed(undefined)
    if (n === 8 && tab !== 8) back(tab)
    if (n === 7 && tab !== 7) setSelected(s.experiment || '')

    if (n !== 2) editPlan(undefined)
    setTab(n)
    if (n >= 0 && n <= 3) setStage(n)
    if (n === -1) sessionStorage.removeItem('alpha-step')
    if (n !== 3) {
      authorize(false)
      prepareTrade(undefined)
    }
    fail('')
    toast('')
    guide(false)
    window.scrollTo(0, 0)
  }
  const saveDraft = () => {
    const v = {
      s,
      p,
      history,
      name,
      when,
      source,
      notes,
      unknown,
      log,
      text,
      parent,
    }
    persist('draft', v)
    setDraft(v)
    toast('已保存在此浏览器的「我的策略」中')
  }
  async function loadDraft(v: Draft) {
    library.choose()
    setContext(freshContext())
    suggest('')
    await loadData(v.source)
    resetResult()
    setS(v.s)
    setP(v.p)
    period(v.history)
    title(v.name)
    dateSet(v.when)
    tell(v.notes)
    ask(v.unknown)
    saveLog(v.log)
    input(v.text)
    fork(v.parent)
    edit(true)
    setPast([])
    casesOpen(!!v.s.cases.length)
  }
  function favorite(q: Quote) {
    if (!saved) return
    const next = stars.some((x) => x.source === source && x.code === q.code)
      ? stars.filter((x) => x.source !== source || x.code !== q.code)
      : [
          { code: q.code, id: saved.id, source, price: q.price, date: when },
          ...stars,
        ]
    persist('stars', next)
    setStars(next)
  }
  function choice(i: number, kind: string) {
    const keyword = unknown[i].includes('启动') ? 'volume' : 'vol'
    if (kind === 'skip' && unknown[i].includes('抗跌'))
      change({ rules: remaining(keyword) })
    if (kind === 'relative') change({ rules: relative(keyword) })
    if (kind === 'bound')
      change({
        rules: [
          ...s.rules,
          { metric: 'volume', op: '<=', value: 2.5, days: 20 },
        ],
      })
    if (kind === 'proxy')
      change({ rules: [...s.rules, ...preset.rules.slice(0, 2)] })
    ask(unknown.filter((_, j) => j !== i))
    compare(undefined)
    saveLog([
      ...log,
      unknown[i] +
        ' → ' +
        ({
          relative: '选择相对强度',
          bound: '上限 2.5 倍',
          proxy: '采用横盘和放量',
          skip: '移除此要求',
          keep: '接受当前定义',
        }[kind] || kind),
    ])
  }
  function remaining(metric: string) {
    const i = s.rules.findIndex(
      (r) =>
        r.metric === metric &&
        ((metric === 'volume' && r.op === '>=' && r.value === 1.5) ||
          (metric === 'vol' && r.op === '<' && r.value === 2)),
    )
    return s.rules.filter((_, j) => i !== j)
  }
  function relative(metric: string): Rule[] {
    return [
      ...remaining(metric),
      { metric: 'strength', op: '>', value: 0, days: 20 },
    ]
  }

  const lock = async (label: string, fn: () => Promise<void>) => {
    if (busy) return
    fail('')
    setBusy(label)
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
      window.scrollTo(0, 0)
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
      const data = await reload()
      const [id, step, accountId] = (
        sessionStorage.getItem('alpha-step') || ''
      ).split('/')
      const record = data.versions.find((v) => v.id === id)
      if (record) {
        await restore(record)
        if ([1, 2, 3].includes(Number(step))) show(+step)
        focus(accountId || '')
      } else {
        const preferred = readLocal<string>('source', '')
        const sourceId =
          preferred === 'demo' ||
          preferred === 'local' ||
          data.feeds?.[preferred]
            ? preferred
            : data.feeds?.cn
              ? 'cn'
              : data.feeds?.hk
                ? 'hk'
                : data.feeds?.hs300
                  ? 'hs300'
                  : 'demo'
        await loadData(sourceId)
      }
    })
    return () => window.removeEventListener('hashchange', refreshModel)
  }, [])
  useEffect(() => {
    if (saved && tab >= 0 && tab <= 3)
      sessionStorage.setItem('alpha-step', [saved.id, tab, account].join('/'))
  }, [saved, tab, account])
  function resetResult() {
    sessionStorage.removeItem('alpha-step')
    search('')
    editPlan(undefined)
    study(undefined)
    setStress(undefined)
    preview(undefined)
    compare(undefined)
    setPrevious(undefined)
    select(undefined)
    diagnosis(undefined)
    display(undefined)
    review(undefined)
    turn(0)
    excluded(false)
    inspect(undefined)
    authorize(false)
    renew(crypto.randomUUID())
    if (tab !== 0) show(0)
    else {
      fail('')
      toast('')
    }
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
    setContext(freshContext())
    suggest('')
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
    casesOpen(false)
    expand(false)
    subscribe(false)
    mirror(false)
    objective('')
    dateSet(last(ds.dates))
  }
  async function restore(v: Version) {
    setContext(freshContext())
    suggest('')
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
    casesOpen(!!v.strategy.cases.length)
  }
  function discussTracker(item: Tracker) {
    if (!saved || saved.id !== item.version) return
    void lock('核对跟踪快照', async () => {
      const data = await call<Dataset>('data?source=' + saved.source)
      if (
        data.snapshot !== item.result.snapshot ||
        last(data.dates) !== item.result.day
      )
        throw Error('行情已变更，请先核对最新名单。')
      library.choose()
      setContext(freshContext())
      setDs(data)
      dateSet(item.result.day)
      setS(saved.strategy)
      setP(saved.plan)
      fork(saved.id)
      resetResult()
      library.prefill('解读跟踪变化')
      desk(true)
    })
  }
  function chooseStudy(
    a: Reading,
    path: Option,
    question: string,
    train: boolean,
  ) {
    if (path.issues.length || !a.study) return
    const accepted = adoption(a, path)
    applyReading(
      { ...accepted, suggested_rank: undefined },
      question + ' · 方案 ' + path.id + ' ' + path.name,
    )
    title('方案 ' + path.id + ' · ' + path.name)
    if (train) {
      show(7)
      setSelected('')
      setLabSeed({
        question,
        name: '方案 ' + path.id + ' · ' + path.name,
        columns: path.columns?.length ? path.columns : a.study.columns,
      })
    }
  }
  function applyReading(answer: Reading, text: string) {
    const res = answer.proposal!
    if (home && !modify)
      title(
        text
          .trim()
          .split(/[，、。]/)[0]
          .slice(0, 14) + '选股',
      )
    window.scrollTo(0, 0)
    suggest(answer.suggested_rank || '')
    tell([...res.notes, '本次使用 ' + answer.used.length + ' 条授权记忆'])
    const unresolved = modify
      ? unknown.filter((x) => !(x.includes('启动') && text.includes('放量')))
      : []
    ask(Array.from(new Set([...unresolved, ...res.unresolved])))
    if (res.rules.length) {
      change({ rules: res.rules, join: res.join })
      edit(true)
      saveLog([...(modify ? log : []), text])
      input('')
    } else {
      show(0)
      input(text)
      saveLog([...(modify ? log : []), text])
    }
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
  async function applyPlan() {
    if (!saved || !replan) return
    const res = await call<{ version: Version; result: Scan }>('screen', {
      ...job,
      snapshot: saved.snapshot,
      parent: saved.id,
      history: replan.days,
      plan: { ...replan.plan, slots: s.count },
    })
    resetResult()
    select(res.version)
    fork(res.version.id)
    display(res.result)
    setP(res.version.plan)
    period(res.version.history)
    setLib({ ...lib, versions: [res.version, ...lib.versions] })
    show(2)
    toast('已另存为新版本，请核对计划后运行回测。旧报告和模拟账户未更改。')
  }
  const d = lib.accounts.find((a) => a.id === account) || lib.accounts[0]
  function trade(item: SymbolRef) {
    const available = lib.accounts.find(
      (a) =>
        a.source === item.source &&
        a.mode === 'manual' &&
        a.state === 'active' &&
        (!item.account || a.id === item.account),
    )
    if (available) focus(available.id)
    prepareTrade(item)
    show(3)
  }
  function fromChatCard(
    strategy: Strategy,
    caption: string,
    question: string,
    step: number,
  ) {
    void lock('保存选股结果', async () => {
      const request = {
        ...job,
        strategy,
        name: caption.slice(0, 50),
        request: question,
        plan: { ...p, slots: strategy.count },
      }
      const result = await call<{ version: Version; result: Scan }>(
        'screen',
        request,
      )
      resetResult()
      select(result.version)
      fork(result.version.id)
      display(result.result)
      title(request.name)
      setS(strategy)
      setP(request.plan)
      edit(true)
      saveLog([question])
      ask([])
      tell(['由对话中的选股卡片确认'])
      input('')
      setLib({ ...lib, versions: [result.version, ...lib.versions] })
      show(step)
    })
  }
  const action = (r: object) =>
    lock('更新虚拟账户', async () =>
      update(await call<Account>('account', { id: d.id, rev: d.rev, ...r })),
    )
  function update(a: Account) {
    diagnosis(undefined)
    focus(a.id)
    setLib({
      ...lib,
      accounts: [a, ...lib.accounts.filter((x) => x.id !== a.id)],
    })
  }
  const unit = source === 'hk' ? '港元' : '元'
  const fields =
    source === 'hk'
      ? { ...lib.fields, cap: '市值（亿港元）', close: '收盘价（港元）' }
      : lib.fields
  const label = (r: Rule) =>
    (['range', 'ma', 'return', 'draw'].includes(r.metric)
      ? r.days + ' 日 '
      : '') + (fields[r.metric] || r.metric)
  const rows = scan
    ? (exclude ? scan.excluded : scan.matches).filter(
        (q) =>
          q.code.includes(query.trim().toUpperCase()) ||
          q.name?.includes(query.trim()),
      )
    : []
  function example(code: string, day: string, like: boolean) {
    if (!ds.codes.includes(code) || ds.dates.indexOf(day) < 22 || day > when) {
      fail('请检查案例代码和截止日，至少需要 23 日历史。')
      window.scrollTo(0, 0)
      return
    }
    casesOpen(true)
    change({
      cases: [
        ...s.cases.filter((c) => c.day !== day || c.code !== code),
        { code, day, like },
      ],
      rank: s.rank === 'model' ? 'volume' : s.rank,
      experiment: null,
    })
  }
  async function exportPy(v: Version) {
    let artifact
    if (v.strategy.experiment) {
      try {
        artifact = (await refreshLab()).items.find(
          (i) => i.id === v.strategy.experiment,
        )?.result?.artifact
      } catch {
        fail('读取固定模型失败')
        return
      }
      if (!artifact) {
        fail('缺少模型参数，导出已停止')
        return
      }
    }
    const cfg = JSON.stringify(
      JSON.stringify({ strategy: v.strategy, plan: v.plan, artifact }),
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
  function newIdea(pid = '', sid?: string, file?: string) {
    if (sid && sid === library.sid && pid === library.pid) {
      window.scrollTo(0, 0)
      library.drawer(false)
      if (working || tab === 7) desk(true)
      else show(-1)
      return
    }
    if (!saved && (log.length || s.rules.length || s.cases.length || text))
      saveDraft()
    clear()
    library.choose(pid, sid)
    if (file) library.attach([file])
    show(-1)
  }
  function openProject(id: string) {
    library.inspect(id)
    show(9)
  }
  function discuss(question = '') {
    const pending = sessionStorage.getItem('alpha-prompt-' + library.sid)
    if (
      pending &&
      question &&
      pending !== question &&
      !confirm('当前对话中有未发送的草稿。用此问题替换草稿？')
    )
      return
    library.prefill(question)
    desk(true)
    window.scrollTo(0, 0)
  }
  const home = tab === -1
  const working = tab >= 0 && tab <= 3
  const shortcuts = [
    { n: -1, icon: Plus, label: '新建选股' },
    { n: 7, icon: FlaskConical, label: '机器学习' },
    { n: 4, icon: FolderOpen, label: '我的策略' },
    { n: 5, icon: Star, label: '自选股' },
    { n: 3, icon: Wallet, label: '模拟盘' },
  ]
  const chooseVersion = (v: Version) =>
    void lock('打开已保存的策略', () => {
      library.choose()
      return restore(v)
    })
  const [memoryProject, rememberProject] = useState('')
  function manageMemory(draft = '') {
    rememberProject(library.view)
    returnChat(assistant)
    library.memory(draft)
    show(8)
  }
  function backToTask() {
    if (returnTab === 9) library.inspect(memoryProject)
    show(returnTab)
    desk(fromChat)
  }
  function applyExperiment(item: Experiment) {
    const j = item.job
    if (
      !item.result ||
      j.source !== source ||
      when < item.result.artifact.valid_from
    ) {
      fail('请切换到实验市场，并选择验证期之后的观察日。')
      window.scrollTo(0, 0)
      return
    }
    if (!saved && (s.rules.length || s.cases.length || text)) saveDraft()
    clear()
    title(j.name.slice(0, 44) + ' · 模型')
    dateSet(when)
    setS({ ...j.strategy, experiment: item.id, rank: 'model', cases: [] })
    setP(j.plan)
    period(j.history)
    fork(j.parent ?? undefined)
    edit(true)
    saveLog(['使用固定模型 ' + item.id + ' · ' + j.name])
    show(0)
    toast(
      '已载入训练时的条件与交易计划，请核对后选股。' +
        (j.snapshot !== ds.snapshot ? '当前行情与训练快照不同。' : ''),
    )
  }
  const switchMarket = (src: string) =>
    void lock('切换行情', async () => {
      await loadData(src)
      await reload()
      persist('source', src)
      if (src !== source) {
        setS({
          ...s,
          cases: [],
          experiment: null,
          rank: s.experiment ? 'volume' : s.rank,
        })
        setPast([])
        fork(undefined)
      }
      resetResult()
      show(home ? -1 : 6)
    })
  const configuration = (
    <div className="settings">
      <label>
        行情来源
        <select
          aria-label="数据源"
          value={source}
          onChange={(e) => switchMarket(e.target.value)}
        >
          {Object.entries(labels).map(([id, name]) => (
            <option
              key={id}
              value={id}
              disabled={
                !['demo', 'local', source].includes(id) && !lib.feeds?.[id]
              }
            >
              {name}
            </option>
          ))}
        </select>
      </label>
      <label>
        观察日
        <input
          type="date"
          aria-label="观察日"
          min={ds.dates[22]}
          max={last(ds.dates)}
          value={when}
          onChange={(e) => {
            dateSet(e.target.value)
            resetResult()
            show(6)
          }}
        />
      </label>
    </div>
  )
  return (
    <WorkActions.Provider
      value={{
        open: inspect,
        trade,
        run: fromChatCard,
        monitor: ({ code }) => {
          setMonitorSeed(code)
          show(5)
        },
      }}
    >
      <div className="lens" aria-busy={!!busy}>
        {instrument && (
          <StockDetail
            item={instrument}
            fields={fields}
            close={() => inspect(undefined)}
          />
        )}
        {library.open && (
          <button
            className="drawerShade"
            aria-label="关闭侧栏"
            onClick={() => library.drawer(false)}
          />
        )}
        <div className={'rail' + (library.open ? ' drawerOpen' : '')}>
          <button className="brand" onClick={() => newIdea()}>
            <Mark />
            AlphaLens
          </button>
          <button
            className="drawerClose"
            aria-label="收起侧栏"
            onClick={() => library.drawer(false)}
          >
            <X />
          </button>
          <div className="shortcuts">
            {shortcuts.map(({ n, icon: Icon, label: txt }) => (
              <button
                key={n}
                aria-current={
                  tab === n && (n !== -1 || !library.current)
                    ? 'page'
                    : undefined
                }
                onClick={() => {
                  if (n === -1) newIdea()
                  else show(n)
                }}
              >
                <Icon />
                {txt}
                {n === 5 && stars.length > 0 && <small>{stars.length}</small>}
              </button>
            ))}
          </div>
          {(s.rules.length > 0 || !!s.cases.length || s.experiment) &&
            !working && (
              <button
                className="resume"
                onClick={() => show(saved ? stage : 0)}
              >
                <History />
                继续研究
              </button>
            )}
          <Directory lib={library} chat={newIdea} folder={openProject} />
          <div className="utilities">
            <button onClick={() => manageMemory()}>
              <BrainCircuit />
              记忆管理
            </button>
            <button onClick={() => show(6)}>
              <Settings2 />
              数据与模型
            </button>
            <button onClick={() => open('agent')}>
              <SlidersHorizontal />
              更多分析工具
              <ArrowUpRight />
            </button>
          </div>
        </div>
        <div className={'canvas' + (home && !library.current ? ' home' : '')}>
          {home && !library.current && <Landscape />}
          <header>
            <button
              className="drawerToggle"
              aria-label="项目与对话"
              onClick={() => library.drawer(true)}
            >
              <PanelLeft />
            </button>
            <button className="phoneBrand" onClick={() => newIdea()}>
              <Mark />
              AlphaLens
            </button>
            <span className="context">
              {home || assistant
                ? library.project?.name || '智能选股'
                : tab === 9
                  ? '研究项目'
                  : tab === 4
                    ? '我的策略'
                    : tab === 5
                      ? '自选股'
                      : tab === 7
                        ? '机器学习'
                        : tab === 8
                          ? '记忆管理'
                          : tab === 6
                            ? '数据与模型'
                            : tabs[tab]}
            </span>
            <div className="row">
              <span className="mock">模拟交易</span>
              <button className="feed" onClick={() => show(6)}>
                <Database />
                {labels[source]}
                <span> · {when}</span>
              </button>
              <button
                className="help"
                aria-label="使用帮助"
                aria-expanded={help}
                onClick={() => guide(!help)}
              >
                <CircleHelp />
              </button>
            </div>
          </header>
          {lastAlert > readAlert && (
            <button role="status" onClick={() => show(5)}>
              行情提醒 · {lastAlert.slice(0, 19).replace('T', ' ')} · 查看自选股
            </button>
          )}
          {busy && (
            <div role="status" className="loading">
              {busy}…
            </div>
          )}
          <div
            className="body"
            ref={(el) => {
              if (el) el.inert = !!busy
            }}
          >
            {help && (
              <div className="note">
                <button
                  className="plain"
                  style={{ float: 'right' }}
                  aria-label="关闭帮助"
                  onClick={() => guide(false)}
                >
                  <X />
                </button>
                <h2>第一次使用</h2>
                <p>
                  从下方示例开始，检查系统理解的条件，再确认选股。点股票代码查看原因，点星号加入自选。回测和模拟都需要单独确认。
                </p>
                <p>
                  {llm
                    ? '已启用模型，解析时会发送描述、筛选条件和勾选的偏好。'
                    : '目前用本地规则理解简短中文，多个条件请用逗号分开。'}
                </p>
                <button onClick={() => show(6)}>数据与模型</button>{' '}
                <button onClick={() => open('agent')}>更多分析工具</button>
              </div>
            )}
            {error && (
              <div role="alert" className="warning">
                {error}{' '}
                <button className="plain" onClick={() => fail('')}>
                  关闭
                </button>
              </div>
            )}
            {status && (
              <div className="note" role="status">
                {status}
              </div>
            )}
            {library.error && (
              <p className="warning">
                {library.error}
                <button
                  onClick={() => {
                    library.fail('')
                    library.refresh()
                  }}
                >
                  重试
                </button>
              </p>
            )}
            {assistant && (
              <button className="plain" onClick={() => desk(false)}>
                ← 返回{tab === 7 ? '机器学习' : tabs[tab]}
              </button>
            )}
            {home && library.project && (
              <button
                className="plain"
                onClick={() => openProject(library.pid)}
              >
                <FolderOpen />
                项目文件 · {library.project.files}
              </button>
            )}
            {(home || assistant) && library.ready && (
              <Conversation
                key={library.sid}
                lib={library}
                remember={manageMemory}
                intro={
                  home ? (
                    <section className="welcome">
                      <h1>{library.project?.name || '想找什么样的股票？'}</h1>
                      <p>
                        {library.project
                          ? '从这个项目开始研究，可引用项目文件与记忆。'
                          : '描述选股想法、提出问题，或比较不同策略。'}
                      </p>
                      <Sources
                        compact
                        source={source}
                        ds={ds}
                        load={switchMarket}
                      />
                    </section>
                  ) : undefined
                }
                tools={
                  home ? (
                    <div className="row entryTools">
                      {' '}
                      <button
                        className="tool"
                        onClick={() => {
                          casesOpen(true)
                          title('相似走势')
                          edit(true)
                          show(0)
                        }}
                      >
                        <ChartCandlestick />
                        找相似走势
                      </button>
                      <button
                        className="tool"
                        onClick={() => {
                          change({
                            rules: [
                              {
                                metric: 'return',
                                days: 10,
                                op: '<',
                                value: 10,
                              },
                            ],
                          })
                          edit(true)
                        }}
                      >
                        <ListFilter />
                        手动选条件
                      </button>
                    </div>
                  ) : undefined
                }
                examples={
                  home
                    ? (send) => (
                        <>
                          {' '}
                          <div className="spread galleryHeading">
                            <h2>试试这些思路</h2>
                            <span className="muted">点击发起对话</span>
                          </div>
                          <div className="gallery">
                            {ideas.map(([caption, desc, q], i) => (
                              <button key={caption} onClick={() => send(q)}>
                                <strong>
                                  {caption}
                                  <ArrowUpRight />
                                </strong>
                                <span>{desc}</span>
                                <MiniChart i={i} />
                              </button>
                            ))}
                          </div>
                          <div className="walk">
                            <span>
                              <Sparkles />
                              理解想法
                            </span>
                            <ChevronRight />
                            <span>确认选股</span>
                            <ChevronRight />
                            <span>历史验证</span>
                            <ChevronRight />
                            <span>模拟交易</span>
                          </div>
                        </>
                      )
                    : undefined
                }
                chooseStudy={chooseStudy}
                adoptCases={(items, o, question) => {
                  const cases = [
                    ...s.cases,
                    ...items.filter(
                      (x) =>
                        !s.cases.some(
                          (c) => x.code === c.code && x.day === c.day,
                        ),
                    ),
                  ]
                  change({ rules: o.rules, join: 'all', cases })
                  casesOpen(true)
                  edit(true)
                  ask([])
                  input('')
                  title('案例对照 · 方案 ' + o.id)
                  saveLog([question, '采用研究正反例 · ' + o.id])
                  tell([
                    '已加入探索期正反例。排序与原研究不同，请重新选股并验证。',
                  ])
                }}
                training={tab === 7 ? hint : undefined}
                reload={reload}
                job={{ ...job, name: job.name || '策略草稿', request: '' }}
                version={tab === 3 && d ? d.version || undefined : saved?.id}
                account={tab === 3 ? d?.id : undefined}
                modelRef={
                  tab === 7
                    ? hint
                      ? undefined
                      : selected || undefined
                    : (s.experiment ?? undefined)
                }
                fields={fields}
                context={context}
                set={(c) => {
                  setContext(c)
                  suggest('')
                }}
                configured={lib.model}
                remote={llm}
                toggle={useLLM}
                close={() => {
                  library.prefill('')
                  desk(false)
                }}
                go={show}
                apply={applyReading}
              />
            )}

            <div hidden={assistant}>
              {((working && (tab !== 3 || !!d)) || tab === 7) && (
                <div className="moduleDiscuss">
                  <button
                    className="plain"
                    onClick={() =>
                      discuss(
                        tab === 7
                          ? '查看训练条件'
                          : tab === 2
                            ? '分析回测'
                            : tab === 3
                              ? '检查模拟盘'
                              : tab === 1
                                ? '预览候选数量'
                                : text,
                      )
                    }
                  >
                    <Sparkles />
                    {tab === 7
                      ? '讨论训练方案'
                      : tab === 2
                        ? '解读这份回测'
                        : tab === 3
                          ? '检查模拟盘'
                          : tab === 1
                            ? '分析选股结果'
                            : '用对话调整条件'}
                  </button>
                </div>
              )}
              {tab === 9 && (
                <ProjectPage
                  key={library.view}
                  lib={library}
                  chat={newIdea}
                  manage={() => manageMemory()}
                />
              )}
              {tab === 4 && (
                <section className="box">
                  <div className="spread">
                    <h2>我的策略</h2>
                    <button
                      onClick={() => {
                        newIdea()
                      }}
                    >
                      新建选股
                    </button>
                  </div>
                  {draft && (
                    <div className="spread">
                      <button
                        onClick={() => lock('载入草稿', () => loadDraft(draft))}
                      >
                        {draft.name} · 继续编辑草稿
                      </button>
                      <button
                        onClick={() => {
                          persist('draft', null)
                          setDraft(undefined)
                        }}
                      >
                        删除草稿
                      </button>
                    </div>
                  )}
                  {tracking.error && (
                    <p className="warning">{tracking.error}</p>
                  )}
                  {tracking.rows.length > 0 && (
                    <p className="muted">
                      正在跟踪 {tracking.rows.filter((x) => x.enabled).length}{' '}
                      个版本 · 点开下方摘要管理跟踪
                    </p>
                  )}
                  {!lib.versions.length && (
                    <p>确认选股后，你可以在这里重新查看结果和回测。</p>
                  )}
                  {lib.versions.map((v) => (
                    <div className="libraryRow" key={v.id}>
                      <div>
                        <h3>{v.name}</h3>
                        <p className="muted">
                          {labels[v.source]} · {v.asof} ·{' '}
                          {v.strategy.rules.length} 条条件 ·{' '}
                          {v.strategy.cases.length} 个案例 · {v.id}
                        </p>
                        {tracking.rows
                          .filter((x) => x.version === v.id)
                          .map((x) => (
                            <details key={x.version}>
                              <summary
                                className={x.error ? 'warning' : 'muted'}
                              >
                                <b>{x.enabled ? '跟踪中' : '跟踪暂停'}</b> ·{' '}
                                {x.error || x.summary}
                              </summary>
                              <Tracking version={v} state={tracking} />
                            </details>
                          ))}
                        {v.parent && (
                          <span className="muted">基于版本 {v.parent}</span>
                        )}
                      </div>
                      <button onClick={() => chooseVersion(v)}>
                        查看结果 <ChevronRight />
                      </button>
                    </div>
                  ))}
                </section>
              )}
              {tab === 5 && (
                <section className="box">
                  <h2>自选股</h2>
                  <p className="muted">
                    记录加入时的收盘价与入选版本。仅保存在当前浏览器。
                  </p>
                  <Monitor
                    watches={watches}
                    discuss={() => discuss('检查行情监控')}
                    key={monitorSeed}
                    seed={monitorSeed}
                    codes={[
                      ...stars
                        .filter((x) => x.source !== 'demo')
                        .map((x) => x.code),
                      ...(d && d.source !== 'demo'
                        ? Object.keys(d.positions)
                        : []),
                      ...(source !== 'demo' && scan
                        ? scan.matches.map((x) => x.code)
                        : []),
                    ]}
                  />
                  {!stars.length && (
                    <p>在候选名单点星号，就能把股票留在这里。</p>
                  )}
                  {stars.map((q, i) => (
                    <div className="libraryRow" key={i}>
                      <button
                        aria-label={'查看个股 ' + q.code}
                        onClick={() =>
                          inspect({ source: q.source, code: q.code })
                        }
                      >
                        {q.source === source ? ds.names?.[q.code] : ''} {q.code}
                      </button>
                      <span>
                        {labels[q.source]} · {q.date} · {q.price}{' '}
                        {q.source === 'hk' ? '港元' : '元'}
                      </span>
                      <div className="row">
                        <button
                          onClick={() => {
                            const v = lib.versions.find((v) => v.id === q.id)
                            if (v) chooseVersion(v)
                            else fail('原版本不可用')
                          }}
                        >
                          查看策略
                        </button>
                        <button
                          onClick={() =>
                            trade({ code: q.code, source: q.source })
                          }
                        >
                          模拟交易
                        </button>
                        <button
                          onClick={() => {
                            const next = stars.filter((x) => x !== q)
                            persist('stars', next)
                            setStars(next)
                          }}
                        >
                          移除
                        </button>
                      </div>
                    </div>
                  ))}
                </section>
              )}
              {tab === 7 && (
                <Laboratory
                  project={library.pid}
                  key={labSeed?.name}
                  seed={labSeed}
                  onHint={setHint}
                  job={job}
                  version={saved?.id}
                  days={ds.dates.indexOf(when) + 1}
                  registry={registry}
                  refresh={refreshLab}
                  selected={selected}
                  select={setSelected}
                  apply={applyExperiment}
                  configure={() => show(6)}
                />
              )}
              {tab === 8 && (
                <>
                  <button onClick={backToTask}>← 返回当前任务</button>
                  <MemoryControl
                    full
                    draft={library.draft}
                    changed={library.refresh}
                    projectName={
                      library.projects.find(
                        (p) =>
                          p.id ===
                          (returnTab === 9 ? memoryProject : library.pid),
                      )?.name
                    }
                    manage={() => {
                      if (
                        returnTab === 9 ||
                        returnTab === 6 ||
                        returnTab === 4 ||
                        returnTab === 5
                      )
                        show(-1)
                      else backToTask()
                    }}
                    context={context}
                    set={(x, using) => {
                      if (
                        using &&
                        returnTab === 9 &&
                        library.pid !== memoryProject
                      )
                        newIdea(memoryProject)
                      setContext(x)
                      suggest('')
                    }}
                  />
                </>
              )}
              {tab === 6 && (
                <section className="box">
                  <h2>行情与观察时间</h2>
                  <p>
                    更改行情或日期后，需要重新确认选股。切换数据源会清除当前草稿中的案例。
                  </p>
                  {configuration}
                  <p className="note">
                    {ds.dates[0]} 至 {last(ds.dates)} · 共 {ds.dates.length}{' '}
                    个交易日 · 最新日线有效 {ds.available} /{' '}
                    {ds.feed?.universe ?? ds.codes.length} 只
                  </p>
                  <Sources source={source} ds={ds} load={switchMarket} />
                  <details>
                    <summary>数据字段与接入说明</summary>
                    <p>{ds.fields?.join('、')}</p>
                    <p>
                      使用本地 CSV 或 HTTPS
                      日线快照，导入后切换到本地日线库。请参阅项目内
                      docs/AlphaLens.md。行情须包含完整的开高低收、成交量、日期和股票代码。
                    </p>
                  </details>
                  <Connection reload={reload} />
                  <div className="row">
                    <button onClick={() => manageMemory()}>记忆管理</button>
                    <button onClick={() => open('agent')}>分析工具</button>
                    <button
                      className="primary"
                      onClick={() =>
                        show(
                          saved
                            ? stage
                            : s.rules.length || s.cases.length || s.experiment
                              ? 0
                              : -1,
                        )
                      }
                    >
                      返回工作台
                    </button>
                  </div>
                </section>
              )}
              {working && (
                <>
                  {(saved || tab === 0) && (
                    <>
                      <div className="spread hero">
                        <input
                          aria-label="策略名称"
                          maxLength={50}
                          value={name}
                          onChange={(e) => {
                            title(e.target.value)
                            resetResult()
                          }}
                        />
                        <span className="muted">
                          {saved ? '已保存 · ' + saved.id : '可编辑草稿'}　
                          {when} 收盘
                        </span>
                      </div>
                      <div className="steps">
                        {tabs.map((t, i) => (
                          <button
                            key={t}
                            className={tab === i ? 'here' : ''}
                            disabled={i > 0 && !saved}
                            onClick={() => show(i)}
                          >
                            <span>{saved && i < tab ? <Check /> : i + 1}</span>
                            {t}
                          </button>
                        ))}
                      </div>
                    </>
                  )}
                  <main className="box">
                    {s.experiment && tab !== 3 && (
                      <div className="note spread">
                        <span>
                          固定模型 {s.experiment} · {p.interval} 日 ·
                          回测仅使用验证期及以后数据
                        </span>
                        <button onClick={() => show(7)}>查看实验</button>
                        {tab === 0 && (
                          <button
                            onClick={() =>
                              change({ experiment: null, rank: 'volume' })
                            }
                          >
                            移除模型
                          </button>
                        )}
                      </div>
                    )}
                    {tab === 0 &&
                      s.cases.length > 0 &&
                      !s.cases.some((c) => c.like) && (
                        <p className="warning">
                          只有反例还无法推断你喜欢的走势，请再添加一个正例。
                        </p>
                      )}
                    {tab === 0 && (
                      <>
                        {suggestion &&
                          !s.experiment &&
                          !s.cases.length &&
                          context.scope !== 'independent' && (
                            <div className="note spread">
                              记忆建议 ·{' '}
                              {
                                rankLabels[
                                  suggestion as keyof typeof rankLabels
                                ]
                              }
                              <button
                                onClick={() => {
                                  change({ rank: suggestion })
                                  suggest('')
                                }}
                              >
                                采用排序
                              </button>
                              <button onClick={() => suggest('')}>忽略</button>
                            </div>
                          )}
                        {log.length > 0 && (
                          <details className="origin">
                            <summary>
                              {log[log.length - 1].split('\n').slice(-1)[0]}
                            </summary>
                            <p style={{ whiteSpace: 'pre-line' }}>
                              {log.join('\n')}
                            </p>
                            {notes.map((n, i) => (
                              <p key={i} className="muted">
                                {n}
                              </p>
                            ))}
                          </details>
                        )}
                        {unknown.length > 0 && (
                          <p className="muted">
                            确认下面的问题后才能选股。你也可以直接在输入框中补充说明。
                          </p>
                        )}
                        {unknown.map((n, i) => (
                          <section key={i} className="question">
                            <h3>{n}</h3>
                            <div className="row">
                              {n.includes('抗跌') && (
                                <>
                                  <button onClick={() => choice(i, 'keep')}>
                                    {n.includes('启动') ? '看放量' : '看低波动'}
                                  </button>
                                  <button onClick={() => choice(i, 'relative')}>
                                    看相对抗跌
                                  </button>
                                  <button
                                    onClick={() =>
                                      lock('试算两种理解', async () => {
                                        const run = async (rules: Rule[]) =>
                                          (
                                            await call<{ codes: string[] }>(
                                              'preview',
                                              {
                                                ...job,
                                                strategy: { ...s, rules },
                                              },
                                            )
                                          ).codes
                                        const [a, b] = await Promise.all([
                                          run(s.rules),
                                          run(
                                            relative(
                                              n.includes('启动')
                                                ? 'volume'
                                                : 'vol',
                                            ),
                                          ),
                                        ])
                                        compare({ a, b })
                                      })
                                    }
                                  >
                                    先比较两组
                                  </button>
                                </>
                              )}
                              {n.includes('上限') && (
                                <>
                                  <button onClick={() => choice(i, 'keep')}>
                                    不设上限
                                  </button>
                                  <button onClick={() => choice(i, 'bound')}>
                                    最多 2.5 倍
                                  </button>
                                </>
                              )}
                              {n.includes('主力动机') && (
                                <button onClick={() => choice(i, 'proxy')}>
                                  用横盘和放量
                                </button>
                              )}
                              {n.includes('指定修改') &&
                                s.rules.map((r, j) => {
                                  const w =
                                    log[log.length - 1]?.match(
                                      /(\d+)(日|个交易日|天|个月|月)/,
                                    )
                                  return (
                                    w &&
                                    ['range', 'ma', 'draw', 'return'].includes(
                                      r.metric,
                                    ) && (
                                      <button
                                        key={j}
                                        onClick={() => {
                                          row(j, {
                                            days:
                                              +w[1] *
                                              (w[2].includes('月') ? 20 : 1),
                                          })
                                          choice(i, label(r))
                                        }}
                                      >
                                        {label(r)}
                                      </button>
                                    )
                                  )
                                })}
                              <button
                                className="plain"
                                onClick={() => choice(i, 'skip')}
                              >
                                忽略这项要求
                              </button>
                            </div>
                            {n.includes('抗跌') && options && (
                              <p>
                                当前解释 {options.a.length} 只，相对抗跌{' '}
                                {options.b.length} 只，共有{' '}
                                {
                                  options.a.filter((k) => options.b.includes(k))
                                    .length
                                }{' '}
                                只。仅第一组有{' '}
                                {options.a
                                  .filter((k) => !options.b.includes(k))
                                  .slice(0, 3)
                                  .join('、') || '无'}
                                ，仅第二组有{' '}
                                {options.b
                                  .filter((k) => !options.a.includes(k))
                                  .slice(0, 3)
                                  .join('、') || '无'}
                                。
                              </p>
                            )}
                          </section>
                        ))}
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
                          <details className="sentence" key={i}>
                            <summary>
                              <span>{i + 1}</span>
                              {explain(r, fields)}
                              <span className="tweak">
                                修改 <ChevronRight />
                              </span>
                            </summary>
                            <div className="rule" key={i}>
                              <select
                                aria-label="指标"
                                value={r.metric}
                                onChange={(e) =>
                                  row(i, { metric: e.target.value })
                                }
                              >
                                {Object.entries(fields).map(([k, n]) => (
                                  <option key={k} value={k}>
                                    {n}
                                  </option>
                                ))}
                              </select>
                              {['range', 'return', 'ma', 'draw'].includes(
                                r.metric,
                              ) ? (
                                <label>
                                  <input
                                    aria-label="交易日窗口"
                                    type="number"
                                    value={r.days}
                                    onChange={(e) =>
                                      row(i, { days: +e.target.value })
                                    }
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
                                onChange={(e) =>
                                  row(i, { value: +e.target.value })
                                }
                              />
                              <button
                                aria-label="删除条件"
                                onClick={() =>
                                  change({
                                    rules: s.rules.filter((_, j) => i !== j),
                                  })
                                }
                              >
                                ×
                              </button>
                            </div>
                          </details>
                        ))}
                        <div className="spread">
                          <button
                            onClick={() =>
                              change({
                                rules: [
                                  ...s.rules,
                                  {
                                    metric: 'close',
                                    op: '>',
                                    value: 0,
                                    days: 20,
                                  },
                                ],
                              })
                            }
                          >
                            ＋ 添加条件
                          </button>
                          <button onClick={saveDraft}>
                            <Bookmark />
                            保存草稿
                          </button>
                        </div>

                        <details
                          open={caseOpen}
                          onToggle={(e) => casesOpen(e.currentTarget.open)}
                        >
                          <summary>
                            按历史走势找相似股{' '}
                            {s.cases.length > 0 &&
                              ' · ' + s.cases.length + ' 个案例'}
                          </summary>
                          <p className="muted">
                            把喜欢的走势作为正例，想避开的走势作为反例。至少添加一个正例，再比较最近
                            21 日走势。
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
                                <option key={k} value={k}>
                                  {ds.names?.[k] || k}
                                </option>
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
                          {caseOpen && (
                            <CaseChart
                              code={ticker}
                              source={source}
                              day={caseDay}
                              dates={ds.dates.filter((x) => x <= when)}
                              select={setCaseDay}
                            />
                          )}
                          <div className="row">
                            <button
                              className="primary"
                              onClick={() => example(ticker, caseDay, true)}
                            >
                              ＋ 正例
                            </button>
                            <button
                              onClick={() => example(ticker, caseDay, false)}
                            >
                              − 反例
                            </button>
                          </div>
                          <span>
                            历史案例
                            <Help label="历史案例" />
                          </span>
                          {s.cases.map((c, i) => (
                            <div key={i} className="spread">
                              <span>
                                {c.like ? '喜欢' : '排除'}　{c.code}　{c.day}
                                {c.known_on && ' · 冻结于 ' + c.known_on}
                              </span>
                              <button
                                onClick={() =>
                                  change({
                                    cases: s.cases.filter((_, j) => j !== i),
                                  })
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
                                onChange={(e) =>
                                  change({ match: e.target.value })
                                }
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
                                  onChange={(e) =>
                                    change({ penalty: +e.target.value })
                                  }
                                />
                              </label>
                            </div>
                          )}
                        </details>
                        <details
                          className="advanced"
                          open={advanced}
                          onToggle={(e) => expand(e.currentTarget.open)}
                        >
                          <summary>高级设置 · 排序、模型和费用</summary>
                          <div className="row">
                            量比
                            <Help label="量比" /> 波动率
                            <Help label="波动率" /> 相对强度
                            <Help label="相对强度" /> 交易成本
                            <Help label="交易成本" />
                          </div>
                          <div className="settings">
                            <label>
                              <span>
                                排序方式{' '}
                                <Help label="分数" text={scoreText(s)} />
                              </span>
                              <select
                                value={s.rank}
                                disabled={!!s.experiment}
                                onChange={(e) =>
                                  change({ rank: e.target.value })
                                }
                              >
                                {Object.entries(rankLabels).map(([k, v]) => (
                                  <option key={k} value={k}>
                                    {k === 'model' && s.experiment
                                      ? '固定实验模型'
                                      : v}
                                  </option>
                                ))}
                              </select>
                            </label>
                            <label>
                              <span>
                                最多持有 / 只<Help label="持仓数量" />
                              </span>
                              <input
                                type="number"
                                value={s.count}
                                onChange={(e) =>
                                  change({ count: +e.target.value })
                                }
                              />
                            </label>
                          </div>
                          {s.rank === 'model' && !s.experiment && (
                            <div className="note">
                              <h3>训练前确认预测目标</h3>
                              <p>
                                每次只用当时已到期的样本训练。默认按 6
                                个量价特征排序，模型得分不代表获利概率。案例与模型需要分开测试。
                              </p>
                              <div className="row">
                                <input
                                  placeholder="例如，未来 20 日跑赢同期中位数"
                                  value={intent}
                                  onChange={(e) => objective(e.target.value)}
                                />
                                <button
                                  onClick={() => {
                                    const match = intent.match(
                                      /(\d+)\s*(日|天|个交易日|个月)|一个月/,
                                    )
                                    const horizon = match
                                      ? match[0] === '一个月'
                                        ? 20
                                        : +match[1] *
                                          (match[2] === '个月' ? 20 : 1)
                                      : 0
                                    if (
                                      !horizon ||
                                      horizon < 2 ||
                                      horizon > 120 ||
                                      !/中位数|正收益|盈利/.test(intent) ||
                                      /指数|大盘|不要|不想/.test(intent)
                                    ) {
                                      fail(
                                        '请指定 2 至 120 个交易日，目标支持正收益或跑赢同期样本中位数。',
                                      )
                                      return
                                    }
                                    change({
                                      objective: intent.includes('中位数')
                                        ? 'median'
                                        : 'positive',
                                    })
                                    setP({ ...p, interval: horizon })
                                  }}
                                >
                                  解析目标
                                </button>
                              </div>
                              <label>
                                目标{' '}
                                <select
                                  value={s.objective || 'median'}
                                  onChange={(e) =>
                                    change({ objective: e.target.value })
                                  }
                                >
                                  <option value="median">
                                    跑赢可评样本中位数
                                  </option>
                                  <option value="positive">净收益大于零</option>
                                </select>
                              </label>{' '}
                              · 预测和调仓均为 {p.interval} 日
                              <p>
                                <label>
                                  <input
                                    type="checkbox"
                                    checked={!!s.factors}
                                    onChange={(e) =>
                                      change({ factors: e.target.checked })
                                    }
                                  />{' '}
                                  增加量价交互、风险调整涨幅和短期动量差 3
                                  个衍生因子
                                </label>
                              </p>
                            </div>
                          )}
                          <h3>模拟参数</h3>
                          <div className="settings">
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
                            {(['cash', 'interval', 'stop'] as const).map(
                              (k) => (
                                <label key={k}>
                                  {planLabels[k].replace('元', unit)}
                                  <input
                                    type="number"
                                    value={p[k]}
                                    onChange={(e) => {
                                      setP({ ...p, [k]: +e.target.value })
                                      resetResult()
                                    }}
                                  />
                                </label>
                              ),
                            )}
                          </div>
                          <details>
                            <summary>费用与撮合假设</summary>
                            <div className="settings">
                              {(['fee', 'tax', 'slip', 'floor'] as const).map(
                                (k) => (
                                  <label key={k}>
                                    {planLabels[k].replace('元', unit)}
                                    <input
                                      type="number"
                                      value={p[k]}
                                      onChange={(e) => {
                                        setP({ ...p, [k]: +e.target.value })
                                        resetResult()
                                      }}
                                    />
                                  </label>
                                ),
                              )}
                            </div>
                            <p>
                              收盘计算等权目标，次日开盘
                              {source === 'hk'
                                ? '按最新每手股数取整。'
                                : '按 100 股取整，限价优先使用行情字段。'}
                              未成交不补单。
                            </p>
                          </details>
                        </details>
                        <details>
                          <summary>本地条件模板</summary>
                          <p className="muted">
                            仅在本浏览器保存筛选条件与排序权重。不会记住资金、账户或案例；载入前可撤销编辑。
                          </p>
                          <div className="row">
                            <button
                              onClick={() => {
                                const next = JSON.stringify({
                                  ...s,
                                  cases: [],
                                  experiment: null,
                                  rank: s.experiment ? 'volume' : s.rank,
                                })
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
                        <div className="spread actions">
                          <button
                            disabled={
                              !!unknown.length ||
                              (!s.rules.length &&
                                !s.cases.length &&
                                s.rank !== 'model')
                            }
                            onClick={() =>
                              lock('预览', async () =>
                                preview(
                                  (
                                    await call<{ codes: string[] }>(
                                      'preview',
                                      job,
                                    )
                                  ).codes.length,
                                ),
                              )
                            }
                          >
                            {checking == null
                              ? '预览入选数量'
                              : '预计入选 ' + checking + ' 只'}
                          </button>
                          <button
                            className="primary"
                            disabled={
                              !!busy ||
                              !!unknown.length ||
                              !ds.codes.length ||
                              (s.cases.length > 0 &&
                                !s.cases.some((c) => c.like)) ||
                              (!s.rules.length &&
                                !s.cases.length &&
                                s.rank !== 'model')
                            }
                            onClick={() => lock('执行筛选', screen)}
                          >
                            确认条件并选股 <ArrowRight />
                          </button>
                        </div>
                      </>
                    )}
                    {tab === 1 && saved && scan && (
                      <>
                        <div className="spread">
                          <h2>
                            {exclude
                              ? '未入选 ' + scan.excluded.length + ' 只'
                              : '命中 ' + scan.matches.length + ' 只'}
                          </h2>
                          <div className="row">
                            <button onClick={() => exportPy(saved)}>
                              导出 Python
                            </button>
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
                              验证历史表现 →
                            </button>
                          </div>
                        </div>
                        <Tracking
                          key={saved.id}
                          version={saved}
                          state={tracking}
                          discuss={discussTracker}
                        />
                        <p className="note">
                          股票池 {scan.total}　可计算及逐层剩余
                          <Help label="筛选过程" />
                          {scan.funnel.join(' → ')}　必需字段缺失{' '}
                          {scan.total - scan.funnel[0]} 只。
                        </p>
                        <p className="muted">
                          {s.cases.length
                            ? '案例相似度'
                            : scan.trained
                              ? '模型排序 · 训练样本 ' + scan.trained
                              : s.experiment
                                ? '固定模型排序'
                                : rankLabels[s.rank as keyof typeof rankLabels]}
                          <Help label="分数" text={scoreText(s)} /> · 版本快照{' '}
                          {saved.snapshot}
                        </p>
                        <div className="row">
                          <button
                            onClick={() => {
                              excluded(!exclude)
                              turn(0)
                            }}
                          >
                            {exclude ? '返回命中' : '查看未入选'}
                          </button>
                          <button
                            onClick={() =>
                              download(
                                JSON.stringify(scan.matches),
                                'matches.json',
                              )
                            }
                          >
                            导出全部命中
                          </button>
                        </div>
                        <button
                          onClick={() => {
                            show(7)
                            setSelected('')
                          }}
                        >
                          <FlaskConical />
                          用当前条件训练模型
                        </button>
                        {scan.model && (
                          <details>
                            <summary>
                              本次模型 · {scan.model.dates.length} 个训练日
                            </summary>
                            <p>
                              {scan.model.dates.slice(-1)} 至{' '}
                              {scan.model.dates[0]}
                              ，预测 {scan.model.horizon} 日
                              {scan.model.objective === 'positive'
                                ? '盈利'
                                : '跑赢中位数'}
                              ，按信号日等权拟合。标准化系数如下。
                            </p>
                            {scan.model.names.map((n, i) => (
                              <p key={n}>
                                {n}　{scan.model!.weights[i].toFixed(3)}
                              </p>
                            ))}
                            <button
                              onClick={() =>
                                download(
                                  JSON.stringify(scan.model, null, 2),
                                  'model.json',
                                )
                              }
                            >
                              导出模型参数
                            </button>
                          </details>
                        )}
                        {saved.parent &&
                          lib.versions.some(
                            (v) =>
                              v.id === saved.parent &&
                              v.snapshot === saved.snapshot &&
                              v.asof === saved.asof,
                          ) && (
                            <details>
                              <summary>与上一版本比较</summary>
                              <button
                                onClick={() =>
                                  lock('对照上一版本', async () =>
                                    setPrevious(
                                      (
                                        await call<{ result: Scan }>(
                                          'run/' + saved.parent,
                                        )
                                      ).result,
                                    ),
                                  )
                                }
                              >
                                比较两份名单
                              </button>
                              {previous && (
                                <p>
                                  同一日期与快照 · 新增{' '}
                                  {scan.matches
                                    .filter(
                                      (q) =>
                                        !previous.matches.some(
                                          (r) => q.code === r.code,
                                        ),
                                    )
                                    .map((q) => q.code)
                                    .join('、') || '无'}
                                  ，移除{' '}
                                  {previous.matches
                                    .filter(
                                      (q) =>
                                        !scan.matches.some(
                                          (r) => q.code === r.code,
                                        ),
                                    )
                                    .map((q) => q.code)
                                    .join('、') || '无'}
                                  。
                                </p>
                              )}
                            </details>
                          )}
                        {!scan.matches.length &&
                          scan.relax?.map(
                            (x) =>
                              x.count > 0 && (
                                <p key={x.index}>
                                  去掉“{explain(s.rules[x.index], fields)}
                                  ”可新增 {x.count} 只。{' '}
                                  <button
                                    onClick={() =>
                                      change({
                                        rules: s.rules.filter(
                                          (_, i) => i !== x.index,
                                        ),
                                      })
                                    }
                                  >
                                    试改草稿
                                  </button>
                                </p>
                              ),
                          )}
                        <label className="search">
                          <Search />
                          <input
                            aria-label="筛选代码"
                            placeholder="按名称或股票代码查找"
                            value={query}
                            onChange={(e) => {
                              search(e.target.value)
                              turn(0)
                            }}
                          />
                        </label>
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
                            没有符合项。可回到条件页核对阈值或查看未入选。
                          </p>
                        ) : (
                          <>
                            <div className="scroll">
                              <table className="candidates">
                                <thead>
                                  <tr>
                                    <th>序号</th>
                                    <th>代码</th>
                                    <th>近 21 日</th>
                                    <th>收盘</th>
                                    <th>
                                      分数
                                      <Help label="分数" text={scoreText(s)} />
                                    </th>
                                    <th>反馈</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {rows
                                    .slice(page * 10, page * 10 + 10)
                                    .map((q, i) => (
                                      <QuoteRow
                                        key={q.code}
                                        {...{
                                          q,
                                          favorite,
                                          marked: stars.some(
                                            (x) =>
                                              x.source === source &&
                                              x.code === q.code,
                                          ),
                                          example,
                                          when,
                                          inspect: () =>
                                            inspect({
                                              source,
                                              code: q.code,
                                              day: when,
                                              quote: q,
                                              strategy: s,
                                            }),
                                          trade: () =>
                                            trade({
                                              source,
                                              code: q.code,
                                              day: when,
                                            }),
                                        }}
                                        n={i + 1 + page * 10}
                                      />
                                    ))}
                                </tbody>
                              </table>
                            </div>
                            <div className="spread">
                              <button
                                disabled={!page}
                                onClick={() => turn(page - 1)}
                              >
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
                        {ds.feed && (
                          <p className="note">
                            使用未复权日线，分红送转可能影响收益。
                            {source === 'hk' &&
                              '按当前每手股数和自设简化费率模拟，未还原历史手数及港股各项税费。'}
                            {['cn', 'hk', 'hs300'].includes(source)
                              ? '当前名单回看历史存在幸存者偏差。'
                              : ''}
                          </p>
                        )}
                        <h2>入选后表现如何？</h2>
                        <p className="muted">
                          每 {p.interval} 个交易日取前 {s.count} 只，观察{' '}
                          {p.interval} 日后的表现。只跟踪信号，不动用模拟账户。
                        </p>
                        <button
                          onClick={() =>
                            lock('研究到期信号', async () =>
                              study(
                                await call<Signals>('signals', {
                                  version: saved.id,
                                }),
                              ),
                            )
                          }
                        >
                          查看信号表现
                        </button>
                        {signals && <SignalResults v={signals} />}
                        <Forward
                          key={saved.id}
                          version={saved}
                          latest={last(ds.dates)}
                        />
                        <hr />
                        <div className="spread">
                          <h2>组合回测</h2>
                          <button
                            onClick={() =>
                              editPlan(
                                replan ? undefined : { plan: p, days: history },
                              )
                            }
                          >
                            {replan ? '放弃更改' : '修改计划'}
                          </button>
                        </div>
                        {replan && (
                          <section className="question">
                            <h3>
                              调整回测计划
                              <Help label="交易成本" />
                            </h3>
                            <div className="settings">
                              <label>
                                回测交易日
                                <input
                                  type="number"
                                  min="5"
                                  max="1250"
                                  value={replan.days}
                                  onChange={(e) =>
                                    editPlan({
                                      ...replan,
                                      days: +e.target.value,
                                    })
                                  }
                                />
                              </label>
                              {(Object.keys(planLabels) as (keyof Plan)[]).map(
                                (k) => (
                                  <label key={k}>
                                    {planLabels[k].replace('元', unit)}
                                    <input
                                      type="number"
                                      value={replan.plan[k]}
                                      onChange={(e) =>
                                        editPlan({
                                          ...replan,
                                          plan: {
                                            ...replan.plan,
                                            [k]: +e.target.value,
                                          },
                                        })
                                      }
                                    />
                                  </label>
                                ),
                              )}
                            </div>
                            <p>
                              修改持有期或资金可能影响模型训练。保存时会重算候选。
                            </p>
                            <button
                              className="primary"
                              onClick={() => lock('保存计划', applyPlan)}
                            >
                              另存并更新候选
                            </button>
                          </section>
                        )}
                        <p>
                          {p.cash.toLocaleString()} {unit} · 最多 {s.count} 只 ·
                          每 {p.interval} 日等权调仓 · 最近至多 {history}{' '}
                          个交易日
                        </p>
                        <p className="muted">
                          次日开盘模拟成交，佣金、卖出税和滑点分别为万分之{' '}
                          {p.fee}、{p.tax} 和 {p.slip}，最低佣金 {p.floor}{' '}
                          {unit}
                          。案例回测从最后一个案例的下一交易日开始。
                        </p>
                        <button
                          disabled={!!busy || !!replan}
                          className="primary"
                          onClick={() =>
                            lock('按历史时点逐期计算', async () =>
                              review(
                                await call<Report>('backtest', {
                                  version: saved.id,
                                }),
                              ),
                            )
                          }
                        >
                          {report ? '重跑回测' : '确认计划并回测'}
                        </button>
                        {report && (
                          <div className="spread">
                            <p className="muted">
                              历史表现仅用于研究，不保证未来收益。
                            </p>
                            <button className="primary" onClick={() => show(3)}>
                              选择模拟模式 →
                            </button>
                          </div>
                        )}
                        {report && <Results data={report} unit={unit} />}
                        {report && (
                          <details>
                            <summary>成本加倍会怎样？</summary>
                            <button
                              onClick={() =>
                                lock('重跑双倍成本', async () =>
                                  setStress(
                                    await call<Report>('stress', {
                                      version: saved.id,
                                    }),
                                  ),
                                )
                              }
                            >
                              试算双倍成本
                            </button>
                            {stress && (
                              <p>
                                佣金、最低佣金、税和滑点同时翻倍，当前策略收益从{' '}
                                {pct(report.b.net)} 变为 {pct(stress.b.net)}
                                ，最大回撤从 {pct(report.b.drawdown)} 变为{' '}
                                {pct(stress.b.drawdown)}。原报告保持不变。
                              </p>
                            )}
                          </details>
                        )}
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
                                    await call('diagnosis', {
                                      version: saved.id,
                                    }),
                                  ),
                                )
                              }
                            >
                              {lib.model
                                ? '发送汇总并生成复盘'
                                : '需先配置模型'}
                            </button>
                            {analysis && (
                              <>
                                <p>{analysis.findings.join(' ')}</p>
                                <p>待验证假设　{analysis.hypothesis}</p>
                                <p>{analysis.change}</p>
                                <button
                                  onClick={() => {
                                    discuss(analysis.change)
                                  }}
                                >
                                  作为新草稿提问
                                </button>
                              </>
                            )}
                          </details>
                        )}
                        {!report && (
                          <button onClick={() => show(3)}>
                            选择模拟模式 →
                          </button>
                        )}
                      </>
                    )}
                    {tab === 3 && (
                      <>
                        <PracticeStart
                          key={(d?.id || 'empty') + (ticket?.code || '')}
                          sources={['demo', ...Object.keys(lib.feeds || {})]}
                          market={source}
                          plan={defaults}
                          seed={ticket}
                          empty={
                            (!saved && !d) ||
                            !!(
                              ticket &&
                              (!d ||
                                d.mode !== 'manual' ||
                                d.state !== 'active' ||
                                d.source !== ticket.source)
                            )
                          }
                          launch={(data) =>
                            void lock('创建独立模拟账户', async () => {
                              const a = await call<Account>('practice', data)
                              update(a)
                              if (a.source !== ticket?.source)
                                prepareTrade(undefined)
                            })
                          }
                        />
                        {lib.versions.length > 0 && (
                          <div className="row strategyLink">
                            <label>
                              从已有策略创建　
                              <select
                                aria-label="选择模拟策略"
                                value={saved?.id || ''}
                                onChange={(e) => {
                                  const v = lib.versions.find(
                                    (x) => x.id === e.target.value,
                                  )
                                  if (!v) return
                                  void lock('读取策略版本', async () => {
                                    if (
                                      !saved &&
                                      (s.rules.length || s.cases.length)
                                    )
                                      saveDraft()
                                    library.choose()
                                    await restore(v)
                                    prepareTrade(undefined)
                                    authorize(false)
                                    renew(crypto.randomUUID())
                                    choose('review')
                                    show(3)
                                    requestAnimationFrame(() => {
                                      const el =
                                        document.querySelector<HTMLDetailsElement>(
                                          '.startLinked',
                                        )
                                      if (el) el.open = true
                                    })
                                  })
                                }}
                              >
                                <option value="" disabled>
                                  选择策略版本
                                </option>
                                {lib.versions.map((v) => (
                                  <option key={v.id} value={v.id}>
                                    {v.name} · {v.asof} · {v.id.slice(-5)}
                                  </option>
                                ))}
                              </select>
                            </label>
                            <Help
                              label="策略账户"
                              text="练习账户由你手动交易，和研究策略独立记账。选择策略后可另开逐笔确认、自动模拟或手动账户。切换此处选项只会载入版本，不会替换已有账户，也不会直接下单。"
                            />
                          </div>
                        )}
                        {saved && (
                          <details className="startLinked" open={!d && !ticket}>
                            <summary>用当前版本新建模拟账户</summary>
                            <p>
                              {saved.name}　{p.cash.toLocaleString()} {unit}　
                              {saved.asof}
                              　最多 {s.count} 只，每 {p.interval} 日调仓
                            </p>
                            <p className="muted">
                              新账户只使用虚拟资金。仅最新快照可启动，不继承回测仓位。自动模式按计划提交，无需逐笔审批。本地自动账户在服务运行且日线已更新时每分钟检查一次。演示账户手动推进日期。
                            </p>
                            <p>
                              <label>
                                <input
                                  type="checkbox"
                                  checked={shadow}
                                  onChange={(e) => {
                                    mirror(e.target.checked)
                                    authorize(false)
                                  }}
                                />{' '}
                                同步建立规则对照账户，比较按原规则自动模拟的表现
                              </label>
                            </p>
                            <p>
                              <label>
                                <input
                                  type="checkbox"
                                  checked={daily}
                                  onChange={(e) => {
                                    subscribe(e.target.checked)
                                    authorize(false)
                                  }}
                                />{' '}
                                每次同步日线时更新观察名单，不改变调仓频率
                              </label>
                            </p>
                            <div className="row">
                              <select
                                aria-label="模拟模式"
                                value={mode}
                                onChange={(e) => {
                                  choose(e.target.value)
                                  authorize(false)
                                }}
                              >
                                {Object.entries(modes).map(([k, v]) => (
                                  <option key={k} value={k}>
                                    {k === 'model' && s.experiment
                                      ? '固定实验模型'
                                      : v}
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
                                        shadow,
                                        daily,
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
                        {d && (
                          <>
                            <div className="row">
                              <select
                                aria-label="切换账户"
                                value={d.id}
                                onChange={(e) => {
                                  focus(e.target.value)
                                  prepareTrade(undefined)
                                }}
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
                            <PaperReview
                              key={d.id + d.rev}
                              uid={d.id}
                              discuss={() => discuss('模拟盘复盘归因')}
                            />
                            {d.mode === 'manual' ? (
                              <ManualDesk
                                key={d.id}
                                account={d}
                                market={ds}
                                marketId={source}
                                disabled={!!busy}
                                action={action}
                                seed={ticket}
                                version={lib.versions.find(
                                  (v) => v.id === d.version,
                                )}
                                symbols={[
                                  ...(source === d.source &&
                                  when <= d.date &&
                                  scan
                                    ? scan.matches
                                        .slice(0, 3)
                                        .map((q) => q.code)
                                    : []),
                                  ...stars
                                    .filter(
                                      (x) =>
                                        x.source === d.source &&
                                        x.date <= d.date,
                                    )
                                    .map((x) => x.code),
                                ]}
                              />
                            ) : (
                              <>
                                <VersionSwitch
                                  key={d.id + ':' + d.rev}
                                  d={d}
                                  versions={lib.versions}
                                  onChange={update}
                                />
                                <Paper
                                  key={d.id}
                                  account={d}
                                  disabled={!!busy}
                                  version={lib.versions.find(
                                    (v) => v.id === d.version,
                                  )!}
                                  action={action}
                                />
                              </>
                            )}
                          </>
                        )}
                      </>
                    )}
                  </main>
                </>
              )}
            </div>
          </div>
        </div>
      </div>
    </WorkActions.Provider>
  )
}
function QuoteRow({
  q,
  favorite,
  marked,
  example,
  when,
  inspect,
  trade,
  n,
}: {
  q: Quote
  favorite: (q: Quote) => void
  marked: boolean
  example: (c: string, d: string, l: boolean) => void
  when: string
  inspect: () => void
  trade: () => void
  n: number
}) {
  return (
    <>
      <tr>
        <td>
          {n}{' '}
          <button
            className="plain"
            aria-pressed={marked}
            aria-label={(marked ? '移出自选 ' : '加入自选 ') + q.code}
            onClick={() => favorite(q)}
          >
            <Star fill={marked ? '#efae39' : 'none'} />
          </button>
        </td>
        <td>
          <button aria-label={'查看个股 ' + q.code} onClick={inspect}>
            {q.name ? (
              <span>
                {q.name}
                <br />
                <small>{q.code} ↗</small>
              </span>
            ) : (
              q.code + ' ↗'
            )}
          </button>
        </td>
        <td>
          <Spark q={q} />
        </td>
        <td>{q.price ?? '—'}</td>
        <td>{q.score?.toFixed(3) ?? '—'}</td>
        <td>
          <button onClick={() => example(q.code, when, true)}>像</button>{' '}
          <button onClick={() => example(q.code, when, false)}>不像</button>{' '}
          <button onClick={trade}>模拟交易</button>
        </td>
      </tr>
    </>
  )
}
