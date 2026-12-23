import { useEffect, useRef, useState } from 'react'
import { BrainCircuit, Check, Sparkles, X } from 'lucide-react'
import { call, Rule, Strategy, Plan } from './types'
import { explain } from './phrasing'

const scopes: Record<string, string> = {
  independent: '独立任务',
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
  proposal?: DraftProposal
  used: string[]
  mode: string
  suggested_rank?: string
  trace: { title: string; tool: string; result: string }[]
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
              ? '不读取历史偏好'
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

type Config = { base_url: string; model: string; configured: boolean }
export function Connection({ reload }: { reload: () => Promise<unknown> }) {
  const [cfg, set] = useState<Config>(),
    [key, input] = useState(''),
    [message, note] = useState(''),
    [busy, wait] = useState(false)
  useEffect(() => {
    call<Config>('connection')
      .then(set)
      .catch((e) => note(e.message))
  }, [])
  async function run(action: string) {
    wait(true)
    note('')
    try {
      if (action === 'reset') {
        set(await call<Config>('connection/reset', {}))
        note('已清除本机覆盖设置，恢复环境配置。')
      } else {
        await call('connection', {
          base_url: cfg!.base_url,
          model: cfg!.model,
          api_key: key,
          save: action === 'save',
        })
        note(
          action === 'save'
            ? '连接成功，配置已保存在本机。'
            : '连接成功，未保存。',
        )
        if (action === 'save') set(await call<Config>('connection'))
      }
      if (action !== 'test') {
        input('')
        await reload()
      }
    } catch (e) {
      note((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <div className="intel">
      <div className="spread">
        <h2>大模型 API</h2>
        <span className="tag">
          {cfg?.configured ? '已配置' : '本地规则可用'}
        </span>
      </div>
      {cfg && (
        <fieldset disabled={busy}>
          <div className="formGrid">
            <label>
              兼容 OpenAI 的接口根地址
              <input
                aria-label="API 地址"
                value={cfg.base_url}
                onChange={(e) => {
                  set({ ...cfg, base_url: e.target.value })
                  input('')
                  note('')
                }}
              />
            </label>
            <label>
              模型名称
              <input
                value={cfg.model}
                onChange={(e) => {
                  set({ ...cfg, model: e.target.value })
                  note('')
                }}
              />
            </label>
            <label>
              API 密钥
              <input
                type="password"
                autoComplete="off"
                placeholder={
                  cfg.configured ? '同一地址可留空沿用' : '仅在本机填写'
                }
                value={key}
                onChange={(e) => {
                  input(e.target.value)
                  note('')
                }}
              />
            </label>
          </div>
          <p className="muted">
            自动追加 /chat/completions。测试只发送一条 JSON 检查消息，可能产生
            API 费用。保存后密钥存入本机权限受限的明文配置文件，也可通过
            LLM_API_KEY 环境变量配置。
          </p>
          <div className="row">
            <button onClick={() => run('test')}>测试连接</button>
            <button className="primary" onClick={() => run('save')}>
              验证并保存
            </button>
            <button
              onClick={() =>
                confirm('清除本机接口设置，恢复环境配置？') && run('reset')
              }
            >
              清除设置
            </button>
          </div>
        </fieldset>
      )}
      {(message || busy) && (
        <p role="status" className="note">
          {busy ? '正在验证连接…' : message}
        </p>
      )}
    </div>
  )
}

export function Assistant({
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
  job: {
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
  const [q, input] = useState(''),
    [reading, result] = useState<Reading>(),
    [error, fail] = useState(''),
    [busy, wait] = useState(false)
  useEffect(() => {
    ref.current?.showModal()
  }, [])
  function nav(n: number) {
    close()
    go(n)
  }
  async function run(text: string) {
    if (busy) return
    input(text)
    wait(true)
    fail('')
    result(undefined)
    try {
      result(
        await call<Reading>('assistant', {
          text,
          job,
          version,
          account,
          model_ref: modelRef,
          context,
          use_model: remote && configured,
        }),
      )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <dialog
      className="agentSide intel"
      ref={ref}
      aria-label="研究助手"
      onCancel={close}
    >
      <div className="spread">
        <div className="row">
          <Sparkles />
          <h2>研究助手</h2>
        </div>
        <button aria-label="关闭助手" onClick={close}>
          <X />
        </button>
      </div>
      <div className="muted">
        {job.source} · {job.asof} · 当前 {job.strategy.rules.length} 条规则{' '}
        {version && '· 策略 ' + version} {modelRef && '· 实验 ' + modelRef}{' '}
        {account && '· 模拟账户 ' + account.slice(-6)}
      </div>
      <fieldset disabled={busy}>
        <MemoryControl
          context={context}
          set={(x) => {
            set(x)
            result(undefined)
          }}
          manage={() => nav(8)}
        />
        {configured ? (
          <label>
            <input
              type="checkbox"
              checked={remote}
              onChange={(e) => {
                toggle(e.target.checked)
                result(undefined)
              }}
            />
            使用大模型
          </label>
        ) : (
          <button onClick={() => nav(6)}>配置大模型</button>
        )}
        <p className="muted">
          {remote && configured
            ? '发送本次问题、规则、勾选的偏好和被查询的汇总，不发送持仓明细。'
            : '本机可查行情、预览选股、起草规则。每次以当前页面为准。'}
        </p>
        <div className="row">
          {[
            '检查行情覆盖',
            '预览候选数量',
            '查看训练条件',
            ...(version ? ['分析回测'] : []),
            ...(account ? ['检查模拟盘'] : []),
          ].map((x) => (
            <button key={x} onClick={() => run(x)}>
              {x}
            </button>
          ))}
        </div>
        <textarea
          aria-label="助手问题"
          value={q}
          maxLength={1500}
          placeholder="例如，找最近温和放量、没有大涨的股票"
          onChange={(e) => {
            input(e.target.value)
            result(undefined)
          }}
        />
        <button className="primary" disabled={!q.trim()} onClick={() => run(q)}>
          {busy ? '核对中…' : '执行只读任务'}
        </button>
      </fieldset>
      {error && <p className="warning">{error}</p>}
      {reading && (
        <>
          <h3>工具记录 · 读取 {reading.used.length} 条记忆</h3>
          {reading.trace.map((x) => (
            <div className="evidence" key={x.tool}>
              <strong>{x.title}</strong>
              <p>{x.result}</p>
            </div>
          ))}
          {reading.advice && (
            <>
              <p>{reading.advice.observation}</p>
              <p className="muted">{reading.advice.uncertainty}</p>
            </>
          )}
          {reading.proposal && (
            <>
              <h3>条件草案</h3>
              {reading.proposal.rules.map((r, i) => (
                <p key={i}>{explain(r, fields)}</p>
              ))}
              {reading.proposal.unresolved.map((x, i) => (
                <p key={i} className="warning">
                  {x}
                </p>
              ))}
              <button
                className="primary"
                onClick={() => {
                  apply(reading, q)
                  close()
                }}
              >
                <Check />
                带入编辑器
              </button>
            </>
          )}
          {reading.trace.some((x) => x.tool === 'lab') && (
            <button onClick={() => nav(7)}>前往训练工作台</button>
          )}
          {version && reading.trace.some((x) => x.tool === 'report') && (
            <button onClick={() => nav(2)}>打开历史验证</button>
          )}
        </>
      )}
    </dialog>
  )
}
