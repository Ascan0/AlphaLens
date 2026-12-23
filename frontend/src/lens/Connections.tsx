import { useState, useEffect } from 'react'
import { KeyRound, Check, Plus, Trash2 } from 'lucide-react'
import { call } from './types'

const services: Record<string, { url: string; models: string[] }> = {
  DeepSeek: {
    url: 'https://api.deepseek.com',
    models: ['deepseek-flash', 'deepseek-v4-pro'],
  },
  OpenAI: {
    url: 'https://api.openai.com/v1',
    models: ['gpt-4.1-mini', 'gpt-4.1', 'gpt-5-mini', 'gpt-6.2-sol'],
  },
  '通义千问 · 北京': {
    url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    models: ['qwen-plus', 'qwen-flash', 'qwen-max'],
  },
  '智谱 GLM': {
    url: 'https://open.bigmodel.cn/api/paas/v4',
    models: ['glm-4.6', 'glm-4.5-flash'],
  },
  '豆包 · 火山方舟': {
    url: 'https://ark.cn-beijing.volces.com/api/v3',
    models: ['doubao-seed-2-2-turbo-261215'],
  },
  'Google Gemini': {
    url: 'https://generativelanguage.googleapis.com/v1beta/openai',
    models: ['gemini-3.1-flash-lite', 'gemini-4-carbon'],
  },
  'Anthropic Claude': {
    url: 'https://api.anthropic.com/v1',
    models: ['claude-opus-5-6', 'claude-sonnet-4-6'],
  },
  自定义兼容接口: { url: '', models: [] },
}
export type Config = {
  base_url: string
  model: string
  active: string
  configured: boolean
  storage: string
  profiles: {
    id: string
    label: string
    model: string
    base_url: string
    storage: string
  }[]
}
export function Connection({ reload }: { reload: () => Promise<unknown> }) {
  const [cfg, set] = useState<Config>(),
    [busy, wait] = useState(false),
    [message, note] = useState(''),
    [editing, edit] = useState(false)
  const [service, provider] = useState('DeepSeek'),
    [url, address] = useState(services.DeepSeek.url),
    [model, choose] = useState(services.DeepSeek.models[0]),
    [key, input] = useState(''),
    [label, name] = useState('')
  useEffect(() => {
    call<Config>('connection')
      .then((x) => {
        set(x)
        edit(!x.configured)
      })
      .catch((e) => note(e.message))
  }, [])
  useEffect(() => {
    function refetch() {
      call<Config>('connection')
        .then(set)
        .catch((e) => note(e.message))
    }
    window.addEventListener('alpha-profile', refetch)
    return () => window.removeEventListener('alpha-profile', refetch)
  }, [])
  function preset(k: string) {
    provider(k)
    address(services[k].url)
    choose(services[k].models[0] || '')
    input('')
    note('')
  }
  async function run(action: string, uid?: string) {
    wait(true)
    note('')
    try {
      if (!cfg) return
      if (action === 'save' || action === 'test') {
        await call('connection', {
          base_url: url,
          model,
          api_key: key,
          label: label || service,
          save: action === 'save',
          profile: cfg.active,
        })
        if (action === 'test') {
          note('连接验证通过，尚未保存。')
          return
        }
        edit(false)
        name('')
      } else if (action === 'reset') await call('connection/reset', {})
      else await call('connection/' + uid + '/' + action, {})
      input('')
      set(await call<Config>('connection'))
      await reload()
      note(
        action === 'delete'
          ? '配置已删除。'
          : action === 'reset'
            ? '已恢复环境配置，保留已存密钥。'
            : '已切换。正在执行的任务仍使用原配置。',
      )
    } catch (e) {
      note((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <div className="intel connection">
      <div className="spread">
        <div className="row">
          <KeyRound />
          <h2>大模型 API</h2>
        </div>
        <button
          disabled={busy}
          onClick={() => {
            edit(!editing)
            input('')
            note('')
          }}
        >
          {editing ? (
            '收起'
          ) : (
            <>
              <Plus />
              添加配置
            </>
          )}
        </button>
      </div>
      {cfg && (
        <fieldset disabled={busy}>
          <p className="muted">
            {cfg.configured
              ? '当前使用 ' +
                cfg.model +
                (cfg.active === 'environment' ? ' · 环境变量' : '')
              : '当前使用本地规则'}{' '}
            · 密钥存入{cfg.storage}
          </p>
          {cfg.profiles.map((x) => (
            <div
              key={x.id}
              className={'profileLine ' + (cfg.active === x.id ? 'chosen' : '')}
            >
              <div>
                <strong>{x.label}</strong> · {x.model}
                <div className="muted">
                  {x.base_url} · {x.storage} · {x.id.slice(-5)}
                </div>
              </div>
              <div className="row">
                {cfg.active === x.id ? (
                  <span className="tag">
                    <Check />
                    当前
                  </span>
                ) : (
                  <button onClick={() => run('activate', x.id)}>切换</button>
                )}
                <button
                  aria-label={'删除配置 ' + x.label}
                  onClick={() =>
                    confirm(
                      '删除 ' + x.label + ' 及其密钥？运行中的请求会继续完成。',
                    ) && run('delete', x.id)
                  }
                >
                  <Trash2 />
                </button>
              </div>
            </div>
          ))}
          {editing && (
            <div className="setupModel">
              <h3>新建模型配置</h3>
              <div className="formGrid">
                <label>
                  模型服务
                  <select
                    value={service}
                    onChange={(e) => preset(e.target.value)}
                  >
                    {Object.keys(services).map((x) => (
                      <option key={x}>{x}</option>
                    ))}
                  </select>
                </label>
                <label>
                  配置名称
                  <input
                    placeholder="例如，日常研究 / 备用账户"
                    maxLength={48}
                    value={label}
                    onChange={(e) => name(e.target.value)}
                  />
                </label>
                <label>
                  预设模型
                  <select
                    value={
                      services[service].models.includes(model) ? model : ''
                    }
                    onChange={(e) => choose(e.target.value)}
                  >
                    {services[service].models.map((x) => (
                      <option key={x}>{x}</option>
                    ))}
                    <option value="">自定义名称</option>
                  </select>
                </label>
              </div>
              <div className="formGrid">
                <label>
                  模型名称或接入点 ID
                  <input
                    value={model}
                    maxLength={100}
                    onChange={(e) => choose(e.target.value)}
                  />
                </label>
                <label>
                  API 密钥
                  <input
                    type="password"
                    autoComplete="off"
                    value={key}
                    maxLength={1000}
                    placeholder={
                      cfg.configured && cfg.base_url === url
                        ? '留空沿用当前密钥'
                        : '仅在本机输入'
                    }
                    onChange={(e) => input(e.target.value)}
                  />
                </label>
              </div>
              <label>
                接口根地址
                <input
                  aria-label="API 地址"
                  value={url}
                  readOnly={!!services[service].url}
                  onChange={(e) => {
                    input('')
                    address(e.target.value)
                  }}
                  placeholder="https://…/v1"
                />
              </label>
              <p className="muted">
                自动追加 /chat/completions。测试发送一条 JSON
                检查消息，可能产生费用。请按账户权限选择模型，或自定义接入点。每次保存都新增独立配置。
              </p>
              <div className="row">
                <button onClick={() => run('test')} disabled={!url || !model}>
                  测试连接
                </button>
                <button
                  className="primary"
                  onClick={() => run('save')}
                  disabled={!url || !model}
                >
                  验证并保存
                </button>
              </div>
            </div>
          )}
          {cfg.active !== 'environment' && (
            <button className="plain" onClick={() => run('reset')}>
              恢复环境配置
            </button>
          )}
        </fieldset>
      )}
      {(message || busy) && (
        <p role="status" className="note">
          {busy ? '正在处理…' : message}
        </p>
      )}
    </div>
  )
}
