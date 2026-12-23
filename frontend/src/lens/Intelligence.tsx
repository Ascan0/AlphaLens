import { StudyView, Study, Reference, References, Option } from './Study'
import { useEffect, useRef, useState } from 'react'
import { BrainCircuit, Check, Sparkles, X } from 'lucide-react'
import { Config } from './Connections'
import { call, Rule, Strategy, Plan } from './types'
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
  manage,
}: {
  context: Context
  set: (c: Context) => void
  full?: boolean
  manage?: () => void
}) {
  const [all, list] = useState<Memory[]>([]),
    [item, edit] = useState(empty),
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
    new Set(all.map((x) => x.project).filter(Boolean)),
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
      edit(empty)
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
            onChange={(e) => set({ ...freshContext(), scope: e.target.value })}
          >
            {Object.entries(scopes).map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </select>
          {scope === 'project' && (
            <select
              aria-label="选择研究项目"
              value={project}
              onChange={(e) =>
                set({ ...context, project: e.target.value, include: [] })
              }
            >
              <option value="">选择项目</option>
              {projects.map((p) => (
                <option key={p}>{p}</option>
              ))}
            </select>
          )}
          <span className="muted">
            {scope === 'independent'
              ? '仅衔接本次对话'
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
      <h3>本机条目 · {all.length}</h3>
      {all.map((x) => (
        <div key={x.id} className="memoryRow">
          <div>
            <strong>
              {x.project || '个人'} · {rankings[x.ranking]}
            </strong>
            <p>{x.text}</p>
          </div>
          <div className="row">
            <button onClick={() => edit(x)}>编辑</button>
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

export function resetSession() {
  const x = crypto.randomUUID().split('-').join('')
  sessionStorage.setItem('alpha-session', x)
  return x
}
type Run = {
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
type Recent = { sid: string; label: string; created: string; status: string }
const active = (r?: Run) =>
  !!r && ['running', 'pausing', 'cancelling'].includes(r.status)

export function Assistant({
  seed,
  chooseStudy,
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
  seed?: string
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
  const ref = useRef<HTMLDialogElement>(null)
  const [sid, selectSession] = useState(
    () => sessionStorage.getItem('alpha-session') || resetSession(),
  )
  const [cfg, config] = useState<Config>(),
    [rows, list] = useState<Run[]>([]),
    [recent, archives] = useState<Recent[]>()
  const [q, input] = useState(
      () => seed || sessionStorage.getItem('alpha-prompt-' + sid) || '',
    ),
    [error, fail] = useState(''),
    [pending, wait] = useState(false),
    [mode, select] = useState(seed ? 'research' : 'assist'),
    [multi, setMulti] = useState(true)
  const [carry, link] = useState(true),
    [refresh, refreshNow] = useState(0),
    [ready, loaded] = useState(false)
  useEffect(() => {
    if (q) sessionStorage.setItem('alpha-prompt-' + sid, q)
    else sessionStorage.removeItem('alpha-prompt-' + sid)
  }, [sid, q])
  const latest = rows[rows.length - 1]
  const running = active(latest)
  const locked = running || latest?.status === 'paused'
  const base = 'sessions/' + sid
  const enabled = !!(cfg?.configured ?? configured) && remote
  const previous = rows.filter((x) => x.status === 'done').slice(-4)
  const destination =
    cfg?.profiles.find((x) => x.id === cfg.active)?.label || cfg?.model
  useEffect(() => {
    ref.current?.showModal()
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
  function changeSession(id?: string) {
    const next = id || resetSession()
    sessionStorage.setItem('alpha-session', next)
    selectSession(next)
    list([])
    loaded(false)
    archives(undefined)
    input(sessionStorage.getItem('alpha-prompt-' + next) || '')
    set(freshContext())
    fail('')
    link(true)
    refreshNow((n) => n + 1)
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
    if (pending || locked || !ready) return
    const cross =
      enabled && carry && previous.some((x) => x.profile !== cfg?.active)
    if (cross && !confirmTransfer()) return
    void act(async () => {
      await call(base + '/tasks', {
        job,
        text,
        version,
        account,
        model_ref: modelRef,
        training,
        context,
        use_model: enabled,
        mode,
        multi: mode === 'research' && multi && text === q.trim(),
        profile: cfg?.active || '',
        carry,
        transfer: cross,
      })
      if (q.trim() === text) {
        sessionStorage.removeItem('alpha-prompt-' + sid)
        input('')
      }
      loaded(false)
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
      !cross &&
      !confirm('继续使用模型处理这项任务及发起时勾选的偏好？')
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
        {now && <h3>{r.text}</h3>}
        <div className="spread">
          <strong aria-live="polite">{r.message}</strong>
          {r.calls > 0 && (
            <span className="muted">
              {r.calls} 次请求 · {r.tokens} tokens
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
            {['failed', 'paused'].includes(r.status) && r.calls < 6 && (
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
        {a?.study && !same && (
          <p className="warning">
            行情快照或观察日已变更，重新研究后才能采用。
          </p>
        )}
        {a?.knowledge && <References items={a.knowledge} />}
        {a?.study ? (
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
            <h3>条件草案 · {draft.join === 'all' ? '全部满足' : '任一满足'}</h3>
            {draft.rules.map((rule, i) => (
              <p key={i}>{explain(rule, fields)}</p>
            ))}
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
            {same ? (
              <button
                className="primary"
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
        {now && a && (
          <>
            <p className="muted">本轮读取 {a.used.length} 条授权记忆</p>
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
  return (
    <dialog
      className="agentSide intel"
      ref={ref}
      aria-label="研究助手"
      onCancel={close}
    >
      <div className="agentHeading spread">
        <div className="row">
          <Sparkles />
          <h2>研究助手</h2>
        </div>
        <div className="row">
          <button disabled={pending} onClick={() => changeSession()}>
            新会话
          </button>
          <button aria-label="关闭助手" onClick={close}>
            <X />
          </button>
        </div>
      </div>
      <div className="spread">
        <span className="muted">
          {job.source} · {job.asof} · {job.strategy.rules.length} 条规则
        </span>
        <button
          className="plain"
          disabled={pending}
          onClick={() =>
            recent
              ? archives(undefined)
              : act(async () => archives(await call<Recent[]>('sessions')))
          }
        >
          会话记录
        </button>
      </div>
      {recent && (
        <div className="archive">
          <p className="muted">
            仅在本机保存。打开会话不会切换当前行情与策略。
          </p>
          {recent.map((r) => (
            <button
              key={r.sid}
              className={sid === r.sid ? 'activeExp' : ''}
              onClick={() => changeSession(r.sid)}
            >
              {r.label}
              <br />
              <small>
                {r.created.replace('T', ' ')} · {r.status}
              </small>
            </button>
          ))}
          {!recent.length && <p>暂无会话</p>}
          {rows.length > 0 && !locked && (
            <button
              onClick={() =>
                confirm('永久删除本次会话的任务与问答记录？') &&
                act(async () => {
                  await call(base + '/clear', {})
                  sessionStorage.removeItem('alpha-prompt-' + sid)
                  changeSession()
                })
              }
            >
              删除当前会话记录
            </button>
          )}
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
      <fieldset disabled={pending}>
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
              aria-label="助手模型"
              value={cfg.active}
              onChange={(e) => {
                const id = e.target.value
                void act(async () => {
                  config(
                    await call<Config>('connection/' + id + '/activate', {}),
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
        <MemoryControl context={context} set={set} manage={() => nav(8)} />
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
        <div className="labTabs">
          {[
            ['ask', '问答'],
            ['assist', '协作'],
            ['research', '研究'],
          ].map(([k, v]) => (
            <button key={k} aria-pressed={mode === k} onClick={() => select(k)}>
              {v}
            </button>
          ))}
        </div>
        {mode === 'research' && (
          <label className="multiCheck">
            <input
              type="checkbox"
              checked={multi}
              onChange={(e) => setMulti(e.target.checked)}
            />
            多假设对照 · 专业 Agent 协作
          </label>
        )}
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
              ' 发送问题、规则、勾选偏好和相关摘要，最多 6 次调用。'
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
            <button key={x} disabled={locked || !ready} onClick={() => run(x)}>
              {x}
            </button>
          ))}
        </div>
        <textarea
          aria-label="助手问题"
          value={q}
          maxLength={1500}
          placeholder={
            latest?.result?.study
              ? '例如，选 B，增加股价大于 12 元'
              : '例如，找长期横盘、可能刚启动的股票'
          }
          onChange={(e) => input(e.target.value)}
        />
        <button
          className="primary"
          disabled={!ready || locked || !q.trim()}
          onClick={() => run(q.trim())}
        >
          {locked ? '任务进行中' : '发送并执行'}
        </button>
      </fieldset>
      {error && (
        <p className="warning" role="alert">
          {error}
        </p>
      )}
      {latest && renderRun(latest, true)}
    </dialog>
  )
}
