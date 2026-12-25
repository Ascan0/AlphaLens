import { PickCard } from './PickCard'
import { StudyView, Study, Reference, References, Option } from './Study'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import {
  ArrowUp,
  BrainCircuit,
  Check,
  FilePlus2,
  Paperclip,
  Settings2,
  X,
} from 'lucide-react'
import { type LibraryState, token } from './Projects'
import { Config } from './Connections'
import { call, Rule, Strategy, Plan, type Example } from './types'
import { explain } from './phrasing'

const scopes: Record<string, string> = {
  independent: '当前会话',
  project: '项目记忆',
  personal: '个人记忆',
}
const rankings: Record<string, string> = {
  '': '仅文字说明',
  volume: '放量优先',
  vol: '低波动优先',
  return: '20 日涨幅',
  strength: '相对强度',
}
type Memory = {
  id?: string
  scope: string
  project: string
  text: string
  ranking: string
  enabled: boolean
}
export type Context = { scope: string; project: string; include: string[] }
export const freshContext = (): Context => ({
  scope: 'independent',
  project: '',
  include: [],
})
const empty: Memory = {
  scope: 'personal',
  project: '',
  text: '',
  ranking: '',
  enabled: true,
}
export type DraftProposal = {
  rules: Rule[]
  join: string
  unresolved: string[]
  notes: string[]
}
export type Reading = {
  choices?: { label: string; text: string }[]
  study?: Study
  knowledge?: Reference[]
  proposal?: DraftProposal
  used: string[]
  mode: string
  suggested_rank?: string
  trace: { title: string; tool: string; result: string; ok?: boolean }[]
  advice?: { observation: string; uncertainty: string }
}
export function MemoryControl({
  context,
  set,
  full = false,
  projectName = '',
  draft = '',
  changed,
  manage,
}: {
  context: Context
  set: (c: Context, using?: boolean) => void
  full?: boolean
  projectName?: string
  draft?: string
  changed?: () => void
  manage?: () => void
}) {
  const [all, list] = useState<Memory[]>([]),
    [item, edit] = useState<Memory>(() => ({
      ...empty,
      project: projectName,
      scope: projectName ? 'project' : 'personal',
      text: draft,
    })),
    [filter, filterBy] = useState(projectName || '*'),
    [notice, notify] = useState(''),
    [err, fail] = useState('')
  const scope = context.scope
  const project = context.project
  useEffect(() => {
    if (!full && scope === 'independent') return
    let alive = true
    call<Memory[]>('memories')
      .then((v) => {
        if (alive) list(v)
      })
      .catch((e) => fail(e.message))
    return () => {
      alive = false
    }
  }, [full, scope])
  const projects = Array.from(
    new Set([projectName, ...all.map((x) => x.project)].filter(Boolean)),
  )
  const available = all.filter(
    (x) =>
      x.enabled &&
      x.scope === scope &&
      (scope === 'personal' || x.project === project),
  )
  async function write(m: Memory, remove = false) {
    fail('')
    try {
      const v = await call<Memory[]>(
        remove ? 'memories/' + m.id + '/delete' : 'memories',
        remove ? {} : m,
      )
      list(v)
      edit({
        ...empty,
        project: projectName,
        scope: projectName ? 'project' : 'personal',
      })
      notify(
        remove
          ? '已删除记忆'
          : m.id
            ? '已更新，需重新勾选才能使用'
            : '已保存。点击下方「在对话中使用」可立即引用。',
      )
      changed?.()
      if (!remove) filterBy(m.scope === 'personal' ? '' : m.project)
      set({ ...context, include: context.include.filter((id) => id !== m.id) })
    } catch (e) {
      fail((e as Error).message)
    }
  }
  if (!full)
    return (
      <div className="memoryInline">
        <div className="row">
          <select
            aria-label="记忆范围"
            value={scope}
            onChange={(e) =>
              set({
                ...freshContext(),
                scope: e.target.value,
                project: e.target.value === 'project' ? projectName : '',
              })
            }
          >
            {Object.entries(scopes)
              .filter(([k]) => k !== 'project' || !!projectName)
              .map(([k, l]) => (
                <option key={k} value={k}>
                  {l}
                </option>
              ))}
          </select>
          {scope === 'project' && <span>{projectName}</span>}
          <span className="muted">
            {scope === 'independent'
              ? '不读取长期记忆'
              : '仅使用勾选项 · ' + context.include.length + ' 条'}
          </span>
          <button className="plain" onClick={manage}>
            管理记忆
          </button>
        </div>
        {scope !== 'independent' &&
          available.map((x) => (
            <label className="memLine" key={x.id}>
              <input
                type="checkbox"
                checked={context.include.includes(x.id!)}
                onChange={(e) =>
                  set({
                    ...context,
                    include: e.target.checked
                      ? [...context.include, x.id!]
                      : context.include.filter((k) => k !== x.id),
                  })
                }
              />
              {x.text} {x.ranking && ' · ' + rankings[x.ranking]}
            </label>
          ))}
        {scope !== 'independent' && !available.length && (
          <p className="muted">没有可用条目。可在管理记忆中创建并启用。</p>
        )}
        {err && <p role="alert">{err}</p>}
      </div>
    )
  return (
    <section className="box intel">
      <div className="row">
        <BrainCircuit />
        <h2>记忆管理</h2>
      </div>
      <p>
        只有你在这里保存的条目才会成为长期记忆。新任务默认独立，历史对话与模拟成交不会自动参与训练。
      </p>
      {draft && !notice && (
        <p className="note">
          从本轮提取的候选记忆，尚未保存。请核对措辞和适用范围。
        </p>
      )}
      <div className="formGrid">
        <label>
          保存范围
          <select
            value={item.scope}
            onChange={(e) => edit({ ...item, scope: e.target.value })}
          >
            <option value="personal">个人记忆</option>
            <option value="project">项目记忆</option>
          </select>
        </label>
        {item.scope === 'project' && (
          <label>
            项目名称
            <input
              aria-label="项目名称"
              maxLength={50}
              list="projects"
              value={item.project}
              onChange={(e) => edit({ ...item, project: e.target.value })}
            />
            <datalist id="projects">
              {projects.map((p) => (
                <option key={p}>{p}</option>
              ))}
            </datalist>
          </label>
        )}
        <label>
          建议的排序方式
          <select
            aria-label="建议排序"
            value={item.ranking}
            onChange={(e) => edit({ ...item, ranking: e.target.value })}
          >
            {Object.entries(rankings).map(([k, v]) => (
              <option value={k} key={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
      </div>
      <textarea
        aria-label="记忆内容"
        value={item.text}
        maxLength={300}
        placeholder="例如，我更关心波动较小的股票。请解释高波动的风险。"
        onChange={(e) => edit({ ...item, text: e.target.value })}
      />
      <div className="row">
        <button
          className="primary"
          disabled={
            !item.text.trim() ||
            (item.scope === 'project' && !item.project.trim())
          }
          onClick={() => write(item)}
        >
          {item.id ? '保存修改' : '添加记忆'}
        </button>
        {item.id && <button onClick={() => edit(empty)}>取消编辑</button>}
      </div>
      <p className="muted">
        文字供授权的大模型参考。本地模式只建议排序。请勿保存密钥或账户信息。修改后需重新勾选。
      </p>
      {err && <p className="warning">{err}</p>}
      {notice && (
        <p className="note" role="status">
          {notice}
        </p>
      )}
      <div className="spread">
        <h3>已保存的记忆</h3>
        <select
          aria-label="筛选记忆"
          value={filter}
          onChange={(e) => filterBy(e.target.value)}
        >
          <option value="*">全部记忆</option>
          <option value="">个人记忆</option>
          {projects.map((p) => (
            <option key={p}>{p}</option>
          ))}
        </select>
      </div>
      {all
        .filter((x) => filter === '*' || filter === x.project)
        .map((x) => (
          <div key={x.id} className="memoryRow">
            <div>
              <strong>
                {x.project || '个人'} · {rankings[x.ranking]}
              </strong>
              <p>{x.text}</p>
            </div>
            <div className="row">
              {x.enabled &&
                (x.scope === 'personal' ||
                  (projectName && projectName === x.project)) &&
                manage && (
                  <button
                    onClick={() => {
                      set(
                        {
                          scope: x.scope,
                          project: x.project,
                          include: context.include.includes(x.id!)
                            ? context.include
                            : context.scope === x.scope &&
                                context.project === x.project
                              ? [...context.include, x.id!]
                              : [x.id!],
                        },
                        true,
                      )
                      manage()
                    }}
                  >
                    在对话中使用
                  </button>
                )}
              <button
                onClick={() => {
                  edit(x)
                  notify('')
                  window.scrollTo(0, 0)
                }}
              >
                编辑
              </button>
              <button onClick={() => write({ ...x, enabled: !x.enabled })}>
                {x.enabled ? '停用' : '启用'}
              </button>
              <button
                onClick={() =>
                  confirm('删除这条记忆？已保存的策略不受影响。') &&
                  write(x, true)
                }
              >
                删除
              </button>
            </div>
          </div>
        ))}
    </section>
  )
}

type Lesson = {
  id: string
  run: string
  asof: string
  start: string
  interval: number
  snapshot: string
  summary: string
  rules: { id: string; rules: Rule[] }[]
}
type Run = {
  files?: string[]
  id: string
  text: string
  mode: string
  model: string
  profile: string
  created: string
  message: string
  status: string
  steps: string[]
  trace: Reading['trace']
  reason?: string
  providers: string[]
  turns: number
  tokens: number
  limit?: number
  calls: number
  elapsed: number
  result?: Reading
  source: string
  asof: string
  snapshot: string
  scope: Context
  strategy: Strategy
  version?: string
}
const active = (r?: Run) =>
  !!r && ['running', 'pausing', 'cancelling'].includes(r.status)

function KnowledgeSearch() {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<{
    total: number
    items: Reference[]
  }>()
  const [failure, fail] = useState('')
  useEffect(() => {
    let live = true
    const timer = window.setTimeout(() => {
      call<{ total: number; items: Reference[] }>(
        'knowledge?q=' + encodeURIComponent(query.trim()),
      )
        .then((x) => {
          if (live) {
            setResults(x)
            fail('')
          }
        })
        .catch((e) => {
          if (live) fail(e.message)
        })
    }, 200)
    return () => {
      live = false
      window.clearTimeout(timer)
    }
  }, [query])
  return (
    <details className="localKnowledge">
      <summary>
        查研究口径{results ? ' · 本地 ' + results.total + ' 条' : ''}
      </summary>
      <input
        type="search"
        maxLength={150}
        aria-label="搜索研究口径"
        placeholder="输入术语，如命中率、回撤、案例相似度"
        value={query}
        onChange={(e) => {
          setResults(undefined)
          setQuery(e.target.value)
        }}
      />
      {failure && <p className="warning">{failure}</p>}
      {results && query.trim() && !results.items.length && (
        <p className="muted">未找到对应口径，请换个关键词。</p>
      )}
      {results?.items.map((x) => (
        <div key={x.key}>
          <strong>{x.title}</strong>
          <p>{x.note}</p>
          <small>
            {x.source} · v{x.revision}
          </small>
        </div>
      ))}
    </details>
  )
}

export function Conversation({
  lib,
  intro,
  examples,
  tools,
  remember,
  chooseStudy,
  adoptCases,
  training,
  reload,
  job,
  version,
  account,
  modelRef,
  context,
  set,
  configured,
  remote,
  toggle,
  close,
  go,
  apply,
  fields,
}: {
  lib: LibraryState
  intro?: ReactNode
  examples?: (send: (text: string) => void) => ReactNode
  tools?: ReactNode
  remember: (draft: string) => void
  adoptCases: (items: Example[], option: Option, text: string) => void
  chooseStudy: (a: Reading, path: Option, text: string, train: boolean) => void
  training?: import('./Laboratory').LabHint
  reload: () => Promise<unknown>
  job: {
    snapshot: string
    strategy: Strategy
    source: string
    asof: string
    name: string
    request: string
    plan: Plan
  }
  version?: string
  account?: string
  modelRef?: string
  context: Context
  set: (x: Context) => void
  configured: boolean
  remote: boolean
  toggle: (x: boolean) => void
  close: () => void
  go: (n: number) => void
  apply: (x: Reading, text: string) => void
  fields: Record<string, string>
}) {
  const { sid, seed } = lib
  const [cfg, config] = useState<Config>(),
    [rows, list] = useState<Run[]>([])
  const [panel, pick] = useState('')
  const [savedMemories, memories] = useState<Memory[]>([])
  const prompt = useRef<HTMLTextAreaElement>(null)
  const lastStatus = useRef('')
  const [q, input] = useState(
      () => seed || sessionStorage.getItem('alpha-prompt-' + sid) || '',
    ),
    [error, fail] = useState(''),
    [pending, wait] = useState(false),
    [mode, select] = useState(
      seed === '解读跟踪变化'
        ? 'ask'
        : seed
          ? 'research'
          : sessionStorage.getItem('alpha-mode-' + sid) || 'assist',
    ),
    [multi, setMulti] = useState(true)
  const [deep, setDeep] = useState(false)
  const advanced = mode === 'research' && multi && deep
  const budget = advanced ? 18 : 6
  const [carry, link] = useState(
      () => sessionStorage.getItem('alpha-carry-' + sid) !== 'off',
    ),
    [refresh, refreshNow] = useState(0),
    [ready, loaded] = useState(false)
  useEffect(() => {
    if (q) sessionStorage.setItem('alpha-prompt-' + sid, q)
    else sessionStorage.removeItem('alpha-prompt-' + sid)
  }, [sid, q])
  useEffect(() => {
    sessionStorage.setItem('alpha-mode-' + sid, mode)
    sessionStorage.setItem('alpha-carry-' + sid, carry ? 'on' : 'off')
  }, [sid, mode, carry])
  const latest = rows[rows.length - 1]
  const running = active(latest)
  const locked = running || latest?.status === 'paused'
  const base = 'sessions/' + sid
  const [lessons, setLessons] = useState<Lesson[]>([])
  const [picked, setPicked] = useState<string[]>([])
  useEffect(() => {
    let live = true
    setLessons([])
    setPicked([])
    if (lib.ready)
      call<Lesson[]>(
        'sessions/experiences/list?' +
          new URLSearchParams({ project: lib.pid, source: job.source }),
      )
        .then((items) => {
          if (live) setLessons(items)
        })
        .catch((e) => {
          if (live) fail(e.message)
        })
    return () => {
      live = false
    }
  }, [lib.ready, lib.pid, job.source, job.asof, sid])
  useEffect(() => {
    if (!multi || mode !== 'research') setPicked([])
  }, [multi, mode])

  const enabled = !!(cfg?.configured ?? configured) && remote
  const previous = rows.filter((x) => x.status === 'done').slice(-4)
  const destination =
    cfg?.profiles.find((x) => x.id === cfg.active)?.label || cfg?.model
  useEffect(() => {
    if (seed) lib.prefill('')
    call<Memory[]>('memories')
      .then(memories)
      .catch((e) => fail(e.message))
    call<Config>('connection')
      .then(config)
      .catch((e) => fail(e.message))
  }, [])
  useEffect(() => {
    let alive = true,
      timer = 0
    async function fetchRuns() {
      try {
        const data = await call<Run[]>(base)
        if (!alive) return
        list(data)
        const recent = data[data.length - 1]
        if (recent && recent.id + recent.status !== lastStatus.current) {
          lastStatus.current = recent.id + recent.status
          lib.refresh()
        }
        loaded(true)
        if (active(data[data.length - 1]))
          timer = window.setTimeout(fetchRuns, 650)
      } catch (e) {
        if (alive) {
          fail((e as Error).message)
          timer = window.setTimeout(fetchRuns, 3000)
        }
      }
    }
    void fetchRuns()
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [base, refresh])
  function nav(n: number) {
    close()
    go(n)
  }
  async function act(fn: () => Promise<void>) {
    wait(true)
    fail('')
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
      refreshNow((x) => x + 1)
    }
  }
  function confirmTransfer() {
    return confirm(
      '将最近最多 4 轮的问题、规则、证据摘要及当前任务进度发送至 ' +
        destination +
        '（' +
        cfg?.base_url +
        '）以继续研究？取消后不发送。',
    )
  }
  function run(text: string) {
    if (pending || locked || !ready || !job.snapshot || !lib.ready) return
    if (lib.attached.length !== activeFiles.length) {
      fail('项目文件尚未就绪，请重新选择引用。')
      return
    }
    if (lib.attached.length && !enabled) {
      fail('请启用大模型解读引用文件，或移除附件。')
      pick('model')
      return
    }
    if (
      lib.attached.length &&
      !confirm(
        '将以下本地文件的完整内容发送至 ' +
          destination +
          '（' +
          cfg?.base_url +
          '）？\n' +
          lib.files
            .filter((f) => lib.attached.includes(token(f)))
            .map((f) => f.name)
            .join('、'),
      )
    )
      return
    pick('')
    const cross =
      enabled && carry && previous.some((x) => x.profile !== cfg?.active)
    if (cross && !confirmTransfer()) return
    const compare =
      mode === 'research' &&
      multi &&
      ![
        '检查行情覆盖',
        '预览候选数量',
        '查看训练条件',
        '分析回测',
        '检查模拟盘',
        '模拟盘复盘归因',
        '检查行情监控',
      ].includes(text)
    void act(async () => {
      await call(base + '/tasks', {
        project_id: lib.pid,
        files: lib.attached,
        job,
        text,
        version,
        account,
        model_ref: modelRef,
        training,
        context,
        use_model: enabled,
        mode,
        experiences: compare ? picked : [],
        multi: compare,
        deep: compare && deep,
        profile: cfg?.active || '',
        carry,
        transfer: cross,
      })
      setPicked([])
      if (q.trim() === text) {
        sessionStorage.removeItem('alpha-prompt-' + sid)
        input('')
      }
      loaded(false)
      lib.refresh()
      window.scrollTo(0, 0)
    })
  }
  function control(action: string) {
    const cross =
      action === 'resume' &&
      latest.profile !== 'local' &&
      cfg?.active !== latest.profile
    if (cross && (!cfg?.configured || !confirmTransfer())) return
    if (
      action === 'resume' &&
      latest.profile !== 'local' &&
      (!cross || !!latest.files?.length) &&
      !confirm(
        '继续使用模型处理这项任务及发起时勾选的偏好和附件？' +
          (latest.files || []).join('、'),
      )
    )
      return
    void act(async () => {
      await call(base + '/tasks/' + latest.id + '/' + action, {
        profile: cfg?.active || '',
        transfer: cross,
      })
    })
  }
  function renderRun(r: Run, now: boolean) {
    const a = r.result
    const draft = a?.proposal
    const same =
      r.source === job.source &&
      r.asof === job.asof &&
      r.snapshot === job.snapshot
    const here = now && same && (r.version ?? undefined) === version
    return (
      <div className="agentResult">
        <div className="muted">
          {r.providers?.length > 1 ? r.providers.join(' → ') : r.model} ·{' '}
          {r.source} · {r.asof} · 衔接 {r.turns} 轮 · {r.elapsed} 秒
        </div>
        {now && <h3 className="userBubble">{r.text}</h3>}
        {!!r.files?.length && (
          <p className="muted">引用文件 · {r.files.join('、')}</p>
        )}
        <div className="spread">
          <strong aria-live="polite">{r.message}</strong>
          {r.calls > 0 && (
            <span className="muted">
              {r.calls}/{r.limit ?? 6} 次请求 · {r.tokens} tokens
            </span>
          )}
        </div>
        {(active(r) || r.status === 'paused') && (
          <>
            <progress
              max={Math.max(1, r.steps.length)}
              value={r.steps.length ? r.trace.length : undefined}
            />
            <p className="muted">{r.steps.slice(r.trace.length).join(' → ')}</p>
          </>
        )}
        {now && (
          <div className="row">
            {r.status === 'running' && (
              <button disabled={pending} onClick={() => control('pause')}>
                暂停
              </button>
            )}
            {['failed', 'paused'].includes(r.status) &&
              r.calls < (r.limit ?? 6) && (
                <button disabled={pending} onClick={() => control('resume')}>
                  继续任务
                </button>
              )}
            {locked && r.status !== 'cancelling' && (
              <button disabled={pending} onClick={() => control('cancel')}>
                取消任务
              </button>
            )}
            {r.status === 'failed' && (
              <button
                onClick={() => {
                  input(r.text)
                  toggle(false)
                }}
              >
                改用本机重试
              </button>
            )}
          </div>
        )}
        {a?.advice && (
          <>
            <p>{a.advice.observation}</p>
            <p className="muted">{a.advice.uncertainty}</p>
          </>
        )}
        {r.reason && <p className="muted">补查依据 · {r.reason}</p>}
        {a?.study && (
          <StudyView
            data={a.study}
            source={r.source}
            adoptCases={
              here &&
              !locked &&
              r.status === 'done' &&
              job.strategy.rank !== 'model' &&
              job.strategy.cases.length <= 23
                ? (items, o) => {
                    if (
                      !confirm(
                        '将所选方案与这对历史案例带入编辑器？当前筛选条件会被替换，已有案例保留。',
                      )
                    )
                      return
                    adoptCases(items, o, r.text)
                    close()
                  }
                : undefined
            }
            quick={
              here && !locked && r.status === 'done'
                ? (o) => (
                    <PickCard
                      key={r.id + o.id}
                      fields={fields}
                      title={'方案 ' + o.id + ' · ' + o.name}
                      job={job}
                      join="all"
                      rules={o.rules}
                      text={r.text}
                    />
                  )
                : undefined
            }
            research={
              now && same && !a.study.full
                ? () => {
                    select('research')
                    setMulti(true)
                    input(r.text)
                    prompt.current?.focus()
                  }
                : undefined
            }
            fields={fields}
            choose={
              same
                ? (o, train) => {
                    if (
                      (!here ||
                        JSON.stringify(r.scope) !== JSON.stringify(context)) &&
                      !confirm(
                        '将历史方案带入当前工作台并覆盖编辑中的筛选条件？',
                      )
                    )
                      return
                    chooseStudy(a, o, r.text, train)
                    close()
                  }
                : undefined
            }
          />
        )}
        {a?.study?.full && r.status === 'done' && r.source === job.source && (
          <button
            disabled={pending || lessons.some((x) => x.run === r.id)}
            onClick={() =>
              void act(async () => {
                const lesson = await call<Lesson>(base + '/experience', {
                  run: r.id,
                  confirmed: true,
                })
                setLessons((xs) => [
                  lesson,
                  ...xs.filter((x) => x.id !== lesson.id),
                ])
              })
            }
          >
            {lessons.some((x) => x.run === r.id)
              ? '已保存到研究经验库'
              : '保存研究经验'}
          </button>
        )}
        {a?.study && !same && (
          <p className="warning">
            行情快照或观察日已变更，重新研究后才能采用。
          </p>
        )}
        {a?.knowledge && <References items={a.knowledge} />}
        {a?.study || (draft?.rules.length && !draft.unresolved.length) ? (
          <details className="studyTrail">
            <summary>查看协作过程 · {r.trace.length} 步</summary>
            {r.trace.map((x) => (
              <div
                key={x.tool}
                className={'evidence ' + (x.ok === false ? 'gap' : '')}
              >
                <strong>{x.title}</strong>
                <p>{x.result}</p>
              </div>
            ))}
          </details>
        ) : (
          r.trace.map((x) => (
            <div
              className={'evidence ' + (x.ok === false ? 'gap' : '')}
              key={x.tool}
            >
              <strong>{x.title}</strong>
              <p>{x.result}</p>
            </div>
          ))
        )}
        {draft && (
          <>
            {here &&
            r.status === 'done' &&
            draft.rules.length > 0 &&
            !draft.unresolved.length ? (
              <PickCard
                key={r.id}
                fields={fields}
                title={r.text.slice(0, 24)}
                job={job}
                join={draft.join}
                rules={draft.rules}
                text={r.text}
              />
            ) : (
              <>
                {' '}
                <h3>
                  条件草案 · {draft.join === 'all' ? '全部满足' : '任一满足'}
                </h3>
                {draft.rules.map((rule, i) => (
                  <p key={i}>{explain(rule, fields)}</p>
                ))}
              </>
            )}
            {draft.notes.map((x, i) => (
              <p key={i} className="muted">
                {x}
              </p>
            ))}
            {draft.unresolved.map((x, i) => (
              <p key={i} className="warning">
                {x}
              </p>
            ))}
            {here && carry && !locked && a?.choices?.length ? (
              <div className="row">
                {a.choices.map((choice) => (
                  <button
                    key={choice.text}
                    disabled={pending}
                    onClick={() => {
                      input(choice.text)
                      prompt.current?.focus()
                    }}
                  >
                    {choice.label}
                  </button>
                ))}
              </div>
            ) : null}
            {same ? (
              <button
                className="plain"
                onClick={() => {
                  if (
                    (!here ||
                      JSON.stringify(r.scope) !== JSON.stringify(context)) &&
                    !confirm('将这份历史草案带入当前编辑器，替换筛选条件？')
                  )
                    return
                  apply(
                    {
                      ...a,
                      suggested_rank:
                        JSON.stringify(r.scope) === JSON.stringify(context)
                          ? a.suggested_rank
                          : undefined,
                    },
                    r.text,
                  )
                  close()
                }}
              >
                <Check />
                带入编辑器
              </button>
            ) : (
              <p>行情或观察日已变化，请在原范围重新核对。</p>
            )}
          </>
        )}
        {a && (
          <div className="row">
            <button
              className="plain"
              onClick={() => {
                const clauses = r.text
                  .split(/[，。；、,;\n]/)
                  .filter((x) =>
                    /偏好|习惯|希望|倾向|更看重|优先|喜欢|不要|只看|避免|倾向|不超过|不低于|记住/.test(
                      x,
                    ),
                  )
                const ruleText = draft?.rules
                  .map((rule) => explain(rule, fields))
                  .join(draft.join === 'all' ? '，' : ' 或 ')
                const note = clauses.length
                  ? clauses.join('，')
                  : ruleText || r.text
                remember(
                  ('研究偏好：' + note.replace(/^请?记住[，：:]?/, '')).slice(
                    0,
                    300,
                  ),
                )
              }}
            >
              <BrainCircuit />
              提取记忆
            </button>
            {lib.pid && (
              <button
                className="plain"
                onClick={() => {
                  const note = [
                    '# ' + r.text,
                    '观察日 ' + r.asof + ' · ' + r.source + ' · ' + r.model,
                    a.advice?.observation,
                    a.advice?.uncertainty,
                    draft &&
                      '筛选条件（' +
                        (draft.join === 'all' ? '全部满足' : '任一满足') +
                        '）',
                    ...(draft?.rules.map(
                      (rule) => '- ' + explain(rule, fields),
                    ) || []),
                    ...(draft?.unresolved.map((x) => '待澄清 · ' + x) || []),
                    ...(a.study?.paths.map(
                      (option) =>
                        '## ' +
                        option.id +
                        ' · ' +
                        option.name +
                        '\n' +
                        option.rules
                          .map((rule) => '- ' + explain(rule, fields))
                          .join('\n'),
                    ) || []),
                    ...r.trace.map((step) => step.title + ' · ' + step.result),
                    a.study?.review?.observation,
                    a.study?.review?.uncertainty,
                  ]
                    .filter(Boolean)
                    .join('\n\n')
                  lib.setExported({
                    pid: lib.pid,
                    name: '研究记录-' + r.id.slice(-6) + '.md',
                    text: note,
                  })
                  lib.inspect(lib.pid)
                  nav(9)
                }}
              >
                <FilePlus2 />
                存为项目笔记
              </button>
            )}
            {!!a.used.length && (
              <details>
                <summary>已用记忆 · {a.used.length}</summary>
                {a.used.map((id) => (
                  <p className="muted" key={id}>
                    {savedMemories.find((m) => m.id === id)?.text || '已删除'}
                    （当前条目）
                  </p>
                ))}
              </details>
            )}
          </div>
        )}
        {now && a && (
          <>
            <div className="row">
              {here && r.trace.some((x) => x.tool === 'lab') && (
                <button onClick={() => nav(7)}>前往训练工作台</button>
              )}
              {here &&
                version &&
                r.trace.some((x) => ['report', 'trial'].includes(x.tool)) && (
                  <button onClick={() => nav(2)}>打开历史验证</button>
                )}
              {here && version && (
                <button onClick={() => nav(3)}>打开模拟盘</button>
              )}
            </div>
          </>
        )}
      </div>
    )
  }
  const modeHint =
    mode === 'research'
      ? '比较假设并验证历史表现'
      : mode === 'assist'
        ? '描述想法，生成可编辑的选股条件'
        : '查询数据或解释研究结果'
  const activeFiles = lib.files.filter((f) => lib.attached.includes(token(f)))
  const readyToSend =
    ready && lib.ready && !locked && !!job.snapshot && !pending
  function panelButton(id: string) {
    pick(panel === id ? '' : id)
  }
  return (
    <section className="conversation intel" aria-label="研究对话">
      {!latest && ready && intro}
      {latest && (
        <div className="threadTitle">
          <h2>{lib.current?.label || rows[0].text.slice(0, 40)}</h2>
          <span className="muted">{rows.length} 轮</span>
        </div>
      )}
      <div className="muted">
        {training &&
          '训练草案 · ' +
            training.interval +
            ' 日 · ' +
            training.options.columns.length +
            ' 个因子'}{' '}
        {version && '策略 ' + version} {modelRef && ' · 实验 ' + modelRef}{' '}
        {account && ' · 账户 ' + account.slice(-6)}
      </div>
      {rows.length > 1 && (
        <details className="pastTurns">
          <summary>本会话此前 {rows.length - 1} 轮</summary>
          {rows.slice(0, -1).map((r) => (
            <details key={r.id}>
              <summary>{r.text}</summary>
              {renderRun(r, false)}
            </details>
          ))}
        </details>
      )}
      {latest && renderRun(latest, true)}
      <fieldset disabled={pending} className="talkComposer">
        {(lib.attached.length > 0 || context.include.length > 0) && (
          <div className="row chips">
            {activeFiles.map((f) => (
              <button
                key={f.id}
                onClick={() =>
                  lib.attach(lib.attached.filter((x) => x !== token(f)))
                }
              >
                <Paperclip />
                {f.name}
                <X />
              </button>
            ))}
            {context.include.map((id) => (
              <button
                key={id}
                onClick={() =>
                  set({
                    ...context,
                    include: context.include.filter((x) => x !== id),
                  })
                }
              >
                <BrainCircuit />
                {savedMemories.find((m) => m.id === id)?.text.slice(0, 22) ||
                  '记忆'}
                <X />
              </button>
            ))}
          </div>
        )}
        <textarea
          ref={prompt}
          aria-label="选股想法"
          value={q}
          maxLength={1500}
          placeholder={
            latest?.result?.study
              ? '继续追问，例如，选 B，增加股价大于 12 元'
              : latest
                ? '继续这次研究…'
                : modeHint + '…'
          }
          onKeyDown={(e) => {
            if (
              !e.nativeEvent.isComposing &&
              e.key === 'Enter' &&
              !e.shiftKey &&
              q.trim()
            ) {
              e.preventDefault()
              run(q.trim())
            }
          }}
          onChange={(e) => input(e.target.value)}
        />
        <div className="talkBar">
          <select
            aria-label="对话模式"
            value={mode}
            onChange={(e) => select(e.target.value)}
          >
            <option value="ask">问答</option>
            <option value="assist">选股</option>
            <option value="research">研究</option>
          </select>
          <button
            className="modelChip"
            aria-label="选择模型"
            aria-expanded={panel === 'model'}
            onClick={() => panelButton('model')}
          >
            {enabled ? cfg?.model || '大模型' : '本机规则'}
          </button>
          <button
            aria-label="记忆与上下文"
            title="记忆与上下文"
            aria-expanded={panel === 'memory'}
            onClick={() => panelButton('memory')}
          >
            <BrainCircuit />
            <span>记忆</span>
          </button>
          {lib.pid && (
            <button
              aria-label="引用项目文件"
              title="引用项目文件"
              aria-expanded={panel === 'files'}
              onClick={() => panelButton('files')}
            >
              <Paperclip />
              <span>文件</span>
            </button>
          )}
          <button
            aria-label="研究选项"
            title="研究选项"
            aria-expanded={panel === 'tools'}
            onClick={() => panelButton('tools')}
          >
            <Settings2 />
          </button>
          <button
            aria-label="发送"
            className="primary sendChat"
            disabled={!readyToSend || !q.trim()}
            onClick={() => run(q.trim())}
          >
            <ArrowUp />
          </button>
        </div>
        {panel && (
          <div className="talkOptions">
            {panel === 'model' && (
              <>
                <div className="agentProvider row">
                  {cfg?.configured ? (
                    <label>
                      <input
                        type="checkbox"
                        checked={remote}
                        onChange={(e) => toggle(e.target.checked)}
                      />
                      使用大模型
                    </label>
                  ) : null}
                  {!!cfg?.profiles.length && (
                    <select
                      aria-label="对话模型"
                      value={cfg.active}
                      onChange={(e) => {
                        const id = e.target.value
                        void act(async () => {
                          config(
                            await call<Config>(
                              'connection/' + id + '/activate',
                              {},
                            ),
                          )
                          window.dispatchEvent(new Event('alpha-profile'))
                          await reload()
                        })
                      }}
                    >
                      {cfg.active === 'environment' && (
                        <option value="environment" disabled>
                          环境配置
                        </option>
                      )}
                      {cfg.profiles.map((x) => (
                        <option value={x.id} key={x.id}>
                          {x.label} · {x.model} · {x.id.slice(-5)}
                        </option>
                      ))}
                    </select>
                  )}
                  <button className="plain" onClick={() => nav(6)}>
                    配置大模型
                  </button>
                </div>
                <p className="muted">
                  {enabled
                    ? '将发送本轮问题、规则、引用内容及授权摘要，每轮最多 ' +
                      budget +
                      ' 次请求。'
                    : '当前由本机规则处理，不会发送给外部模型。'}
                </p>
              </>
            )}
            {panel === 'memory' && (
              <>
                <MemoryControl
                  projectName={lib.project?.name}
                  context={context}
                  set={set}
                  manage={() => remember('')}
                />
                {previous.length > 0 && (
                  <label className="muted">
                    <input
                      type="checkbox"
                      checked={carry}
                      onChange={(e) => link(e.target.checked)}
                    />
                    衔接最近 4 轮内的同范围摘要
                  </label>
                )}
              </>
            )}
            {panel === 'files' && (
              <>
                <p className="muted">
                  从「{lib.project?.name}」引用到本对话，每轮发送前确认。最多 3
                  份，共 12,000 字。
                </p>
                {lib.files.map((f) => (
                  <label key={f.id}>
                    <input
                      type="checkbox"
                      checked={lib.attached.includes(token(f))}
                      disabled={
                        lib.attached.length >= 3 &&
                        !lib.attached.includes(token(f))
                      }
                      onChange={(e) =>
                        lib.attach(
                          e.target.checked
                            ? [...lib.attached, token(f)]
                            : lib.attached.filter((x) => x !== token(f)),
                        )
                      }
                    />
                    {f.name} · {f.text.length} 字
                  </label>
                ))}
                <button
                  onClick={() => {
                    lib.inspect(lib.pid)
                    nav(9)
                  }}
                >
                  管理项目文件
                </button>
              </>
            )}
            {panel === 'tools' && (
              <>
                <KnowledgeSearch />
                <p className="muted">
                  {mode === 'research'
                    ? multi
                      ? '固定明确条件，对照三种解释，分别回测和复核成本。'
                      : '预览后做临时回测，模糊词仍会触发多方案研究。'
                    : mode === 'ask'
                      ? '只查询与解释，不生成条件草稿。'
                      : '起草和预览筛选条件，由你决定是否采用。'}
                  {enabled
                    ? '将向 ' +
                      cfg?.model +
                      ' 发送问题、规则、勾选偏好和相关摘要，最多 ' +
                      budget +
                      ' 次调用。'
                    : '本机使用规则和当前数据。'}
                </p>
                <div className="row">
                  {[
                    '检查行情覆盖',
                    '预览候选数量',
                    '查看训练条件',
                    ...(version ? ['分析回测'] : []),
                    ...(account ? ['检查模拟盘'] : []),
                  ].map((x) => (
                    <button
                      key={x}
                      disabled={locked || !ready}
                      onClick={() => run(x)}
                    >
                      {x}
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
        )}
      </fieldset>
      {error && (
        <p className="warning" role="alert">
          {error}
        </p>
      )}
      {mode === 'research' && multi && (
        <details className="p1Box">
          <summary>研究经验库 · 已选 {picked.length} / 3</summary>
          <p className="muted">
            只显示当前项目与市场的记录。手动勾选后，仅用于本次多假设研究的最终复核。启用模型会向所选服务发送勾选的规则和汇总。
          </p>
          {!lessons.length && <p>完成研究后，点结果下方的「保存研究经验」。</p>}
          <div className="p1List">
            {lessons.map((x) => (
              <article key={x.id}>
                <div className="spread">
                  <label>
                    <input
                      type="checkbox"
                      checked={picked.includes(x.id)}
                      disabled={
                        x.asof > job.asof ||
                        (!picked.includes(x.id) && picked.length >= 3)
                      }
                      onChange={(e) =>
                        setPicked(
                          e.target.checked
                            ? [...picked, x.id]
                            : picked.filter((i) => i !== x.id),
                        )
                      }
                    />
                    {x.start} 至 {x.asof} · {x.interval} 日调仓{' '}
                    {x.asof > job.asof ? ' · 晚于观察日' : ''}
                  </label>
                  <button
                    disabled={pending}
                    onClick={() => {
                      if (
                        confirm(
                          '从经验库删除这条记录？已完成的研究保留原复核结果。',
                        )
                      )
                        void act(async () => {
                          await call(
                            'sessions/experiences/' + x.id + '/delete',
                            { project: lib.pid },
                          )
                          setPicked(picked.filter((i) => i !== x.id))
                          setLessons(lessons.filter((i) => i.id !== x.id))
                        })
                    }}
                  >
                    删除
                  </button>
                </div>
                <p>{x.summary}</p>
                <details>
                  <summary>原始条件 · {x.snapshot}</summary>
                  {x.rules.map((p) => (
                    <p key={p.id}>
                      {p.id} ·{' '}
                      {p.rules.map((r) => explain(r, fields)).join('，') ||
                        '无附加条件'}
                    </p>
                  ))}
                </details>
              </article>
            ))}
          </div>
        </details>
      )}
      <div className="talkFoot">
        {mode === 'research' ? (
          <div className="researchSettings">
            <label>
              <input
                type="checkbox"
                checked={multi}
                onChange={(e) => setMulti(e.target.checked)}
              />
              多假设对照
            </label>
            {multi && (
              <label>
                <input
                  type="checkbox"
                  checked={deep}
                  onChange={(e) => setDeep(e.target.checked)}
                />{' '}
                自主迭代
              </label>
            )}
            {advanced && (
              <span>
                最多 2 轮 · 自动找正反例 · 留出验证
                {enabled ? ' · 最多 18 次模型请求，可能计费' : ''}
              </span>
            )}
          </div>
        ) : (
          <span className="keyTips">Enter 发送 · Shift + Enter 换行</span>
        )}
        <span>
          {enabled ? '发送至 ' + destination : '仅本机'}
          {previous.length ? (carry ? ' · 衔接本对话' : ' · 不带历史') : ''}
        </span>
      </div>
      {!latest && ready && tools}
      {!latest && readyToSend && examples?.(run)}
    </section>
  )
}
