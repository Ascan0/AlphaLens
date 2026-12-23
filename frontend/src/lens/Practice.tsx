import { useContext, useEffect, useState } from 'react'
import { Wallet, Plus } from 'lucide-react'
import {
  call,
  download,
  money,
  pct,
  type Account,
  type Dataset,
  type Plan,
  type Version,
} from './types'
import { WorkActions, type SymbolRef } from './Stock'
import { Help } from './Explain'
import { labels } from './Sources'
import { Plot } from './Views'

type StartProps = {
  sources: string[]
  market: string
  seed?: SymbolRef
  plan: Plan
  launch: (data: object) => void
  empty: boolean
}
const types: Record<string, string> = {
  market: '市价',
  limit: '限价',
  stop: '触发',
}
export function PracticeStart({
  sources,
  market,
  seed,
  plan,
  launch,
  empty,
}: StartProps) {
  const [show, toggle] = useState(empty),
    [source, change] = useState(seed?.source || market)
  const [data, set] = useState<Dataset>(),
    [day, date] = useState(''),
    [name, title] = useState('我的练习账户')
  const [error, fail] = useState(''),
    [cash, fund] = useState(100000),
    [nonce] = useState(() => crypto.randomUUID())
  const [params, update] = useState({ ...plan, slots: 20 })
  useEffect(() => {
    if (!show) return
    let live = true
    fail('')
    set(undefined)
    call<Dataset>('data?source=' + source)
      .then((d) => {
        if (live) {
          set(d)
          date(
            source === seed?.source && seed.day && d.dates.includes(seed.day)
              ? seed.day
              : d.dates[d.dates.length - 1],
          )
        }
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [source, show, seed])
  return (
    <section className="practiceStart">
      <div className="spread">
        <h2>
          <Wallet /> 模拟盘
        </h2>
        <button aria-expanded={show} onClick={() => toggle(!show)}>
          <Plus />
          {show ? '收起开户' : '新建练习账户'}
        </button>
      </div>
      {show && (
        <div className="practiceForm">
          <h3>独立练习 · 手动交易</h3>
          <p className="muted">
            无需先选股。可从过去的交易日逐日练习，或从最近一日开始等待行情更新。仅使用虚拟资金。
          </p>
          <div className="settings">
            <label>
              账户名称
              <input
                value={name}
                maxLength={50}
                onChange={(e) => title(e.target.value)}
              />
            </label>
            <label>
              股票池
              <select
                aria-label="账户股票池"
                value={source}
                onChange={(e) => change(e.target.value)}
              >
                {[...new Set([source, ...sources])].map((x) => (
                  <option key={x} value={x}>
                    {labels[x]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              初始资金 · {source === 'hk' ? '港元' : '元'}
              <input
                type="number"
                min={1000}
                max={1e9}
                value={cash}
                onChange={(e) => fund(+e.target.value)}
              />
            </label>
            <label>
              起始交易日
              <select value={day} onChange={(e) => date(e.target.value)}>
                {data?.dates
                  .slice()
                  .reverse()
                  .map((x) => (
                    <option key={x}>{x}</option>
                  ))}
              </select>
            </label>
            <label>
              最多持有（只）
              <input
                type="number"
                min={1}
                max={50}
                value={params.slots}
                onChange={(e) => update({ ...params, slots: +e.target.value })}
              />
            </label>
            <label>
              回撤暂停线 %（0 关闭）
              <input
                type="number"
                min={0}
                max={100}
                value={params.stop}
                onChange={(e) => update({ ...params, stop: +e.target.value })}
              />
            </label>
          </div>
          {data && (
            <div className="row">
              <button
                className="plain"
                onClick={() =>
                  date(data.dates[Math.max(0, data.dates.length - 61)])
                }
              >
                从 60 日前练习
              </button>
              <span className="muted">
                {day} 起 ·{' '}
                {source === 'demo'
                  ? '演示日历可手动推进'
                  : '可回放 ' +
                    (data.dates.length - 1 - data.dates.indexOf(day)) +
                    ' 日'}
              </span>
            </div>
          )}
          <details>
            <summary>费用与滑点</summary>
            <Help label="交易成本" />
            <div className="settings">
              {(['fee', 'floor', 'tax', 'slip'] as const).map((k, i) => (
                <label key={k}>
                  {
                    [
                      '佣金（万分之）',
                      '最低佣金',
                      '卖出税（万分之）',
                      '滑点（万分之）',
                    ][i]
                  }
                  <input
                    type="number"
                    value={params[k]}
                    onChange={(e) =>
                      update({ ...params, [k]: +e.target.value })
                    }
                  />
                </label>
              ))}
            </div>
          </details>
          {error && <p className="warning">{error}</p>}
          <button
            className="primary"
            disabled={!data || !day || !name.trim() || cash < 1000}
            onClick={() =>
              launch({
                source,
                snapshot: data?.snapshot,
                nonce,
                name,
                asof: day,
                plan: { ...params, cash },
                confirmed: true,
              })
            }
          >
            确认开设模拟账户
          </button>
        </div>
      )}
    </section>
  )
}

type Position = {
  code: string
  name?: string
  price: number
  shares: number
  cost: number
  value: number
  pnl: number
  quoted: boolean
}
type Portfolio = {
  rev: number
  remaining: number
  positions: Position[]
  ticket?: {
    name?: string
    code: string
    lot: number
    price: number
    shares: number
    quoted: boolean
    available: number
  }
}
type Props = {
  account: Account
  version?: Version
  seed?: SymbolRef
  action: (body: object) => void
  disabled: boolean
  market: Dataset
  marketId: string
  symbols: string[]
}
export function ManualDesk({
  account: d,
  version,
  action,
  disabled,
  seed,
  market,
  marketId,
  symbols,
}: Props) {
  const plan = d.plan || version!.plan
  const actions = useContext(WorkActions)!
  const [other, load] = useState<Dataset>()
  const [code, select] = useState(
    seed?.source === d.source && (!seed.day || seed.day <= d.date)
      ? seed.code
      : '',
  )
  const [side, direction] = useState('buy'),
    [kind, type] = useState('market')
  const [shares, size] = useState(0),
    [price, setPrice] = useState(0)
  const [book, fill] = useState<Portfolio>(),
    [error, fail] = useState(''),
    [section, tab] = useState('持仓')
  const [filter, search] = useState('')
  const ds = marketId === d.source ? market : other
  const total = d.curve[d.curve.length - 1][1],
    prev = d.curve[Math.max(0, d.curve.length - 2)][1]
  const reserved = d.pending.reduce((a, o) => a + (o.reserve || 0), 0)
  const active = d.state === 'active',
    buying = side === 'buy'
  useEffect(() => {
    let live = true
    if (marketId !== d.source)
      call<Dataset>('data?source=' + d.source)
        .then((r) => {
          if (live) load(r)
        })
        .catch((e) => {
          if (live) fail(e.message)
        })
    return () => {
      live = false
    }
  }, [d.source, marketId])
  useEffect(() => {
    if (seed?.source === d.source && (!seed.day || seed.day <= d.date)) {
      select(seed.code)
      direction('buy')
      size(0)
      setPrice(0)
    }
  }, [seed, d.source])
  useEffect(() => {
    let live = true
    fail('')
    const id = setTimeout(
      () =>
        call<Portfolio>(
          'practice/' +
            d.id +
            '?code=' +
            encodeURIComponent(ds?.codes.includes(code) ? code : ''),
        )
          .then((r) => {
            if (live) {
              if (r.rev !== d.rev) fail('账户已变化，请刷新')
              else fill(r)
            }
          })
          .catch((e) => {
            if (live) fail(e.message)
          }),
      130,
    )
    return () => {
      live = false
      clearTimeout(id)
    }
  }, [d.id, d.rev, code, ds])
  const ticket =
    book?.rev === d.rev && book.ticket?.code === code ? book.ticket : undefined
  const lot = ticket?.lot || 100
  const estimatedPrice =
    kind === 'market'
      ? (ticket?.price || 0) * (1 + ((buying ? 1 : -1) * plan.slip) / 10000)
      : kind === 'limit'
        ? price
        : price * (1 + ((buying ? 1 : -1) * plan.slip) / 10000)
  const max =
    ticket && estimatedPrice > 0
      ? buying
        ? Math.max(
            0,
            Math.floor(
              Math.min(
                ticket.available - plan.floor,
                ticket.available / (1 + plan.fee / 10000),
              ) /
                estimatedPrice /
                lot,
            ) * lot,
          )
        : ticket.shares
      : 0
  const amount = estimatedPrice * shares
  const fees = amount
    ? Math.max(plan.floor, (amount * plan.fee) / 10000) +
      (buying ? 0 : (amount * plan.tax) / 10000)
    : 0
  const pending = d.pending.some((o) => o.code === code)
  const reason = !ticket
    ? '请选择账户股票池中的股票'
    : !ticket.quoted && buying
      ? '当日没有可买报价'
      : pending
        ? '已有委托，请先撤销'
        : kind !== 'market' && price <= 0
          ? '请输入委托价格'
          : !shares || shares % lot
            ? '数量需为 ' + lot + ' 股的整数倍'
            : shares > max
              ? '超出可买或可卖数量'
              : ''
  const open = (code: string) =>
    actions.open({ source: d.source, code, account: d.id })
  const matched = ds?.codes
    .filter((c) => c.includes(code) || ds.names?.[c]?.includes(code))
    .slice(0, 40)
  const records = [...d.events]
    .reverse()
    .filter(
      (o) =>
        (section !== '成交' || o.filled) &&
        (!filter ||
          o.code.includes(filter) ||
          ds?.names?.[o.code]?.includes(filter)),
    )
  function choose(c: string, s: string) {
    select(c)
    direction(s)
    setPrice(0)
    size(0)
  }
  return (
    <section className="manualDesk">
      <div className="spread">
        <h2>{d.name}</h2>
        <span className="tag">
          {labels[d.source]} · {d.date} ·{' '}
          {active ? '运行中' : d.state === 'paused' ? '暂停' : '已终止'}
        </span>
      </div>
      <div className="metrics">
        <div>
          总资产 · {d.source === 'hk' ? '港元' : '元'}
          <b>{money(total)}</b>
        </div>
        <div>
          可用现金
          <Help label="可用现金" />
          <b>{money(d.cash - reserved)}</b>
        </div>
        <div>
          持仓市值<b>{money(total - d.cash)}</b>
        </div>
        <div>
          净收益
          <Help label="净收益" />
          <b>{pct(total / plan.cash - 1)}</b>
        </div>
      </div>
      <div className="row muted">
        <span>当日盈亏 {money(total - prev)}</span>
        <span>
          已实现盈亏 {money((d.closed || []).reduce((n, x) => n + x.profit, 0))}
          <Help
            label="已实现盈亏"
            text="所有已卖出份额按买入均价计算的价差总额，再扣除买入费用分摊、卖出佣金与模拟卖出税。不含未卖出的浮动盈亏。"
          />
        </span>
        <span>委托占款 {money(reserved)}</span>
        <span>
          最大回撤 {pct(d.drawdown)}
          <Help label="最大回撤" />
        </span>
        <span>已成交 {d.events.filter((o) => o.filled).length} 笔</span>
      </div>
      {d.daily && (
        <p className="muted">
          策略观察 · {d.watch?.join('、') || '推进后刷新'}
        </p>
      )}
      {d.shadow && (
        <p className="muted">
          规则对照净收益{' '}
          {pct(d.shadow.curve[d.shadow.curve.length - 1][1] / plan.cash - 1)} ·
          净值页查看两条曲线
        </p>
      )}
      {d.audit_error && <p className="warning">账目未核平，账户已暂停。</p>}
      {seed && seed.source === d.source && seed.day && seed.day > d.date && (
        <p className="warning">
          选股观察日晚于账户日期，未带入未来的候选。可先推进账户或另开练习账户。
        </p>
      )}
      {error && <p className="warning">{error}</p>}
      {d.state !== 'stopped' && (
        <div className="row controlDay">
          {active && (
            <button
              className="primary"
              disabled={disabled || book?.remaining === 0}
              onClick={() => {
                action({ action: 'step' })
                tab('持仓')
              }}
            >
              推进下一交易日
            </button>
          )}
          <Help label="交易日推进" />
          <span className="muted">
            {book?.remaining === 0
              ? '等待新日线'
              : book
                ? '还可推进 ' + book.remaining + ' 日'
                : ''}
          </span>
          <button
            disabled={disabled || !!d.audit_error}
            onClick={() => action({ action: active ? 'pause' : 'resume' })}
          >
            {active ? '暂停并撤单' : '恢复'}
          </button>
          <button
            disabled={disabled}
            onClick={() =>
              confirm('终止账户并撤销所有委托，保留记录和持仓快照？') &&
              action({ action: 'stop' })
            }
          >
            终止
          </button>
        </div>
      )}
      {active && (
        <div className="ticket">
          <div className="spread">
            <div className="row">
              {['buy', 'sell'].map((s) => (
                <button
                  key={s}
                  aria-pressed={side === s}
                  className={side === s ? 'activeExp' : ''}
                  onClick={() => choose(code, s)}
                >
                  {s === 'buy' ? '买入' : '卖出'}
                </button>
              ))}
            </div>
            <span>
              委托方式
              <Help label="委托方式" />
            </span>
          </div>
          {symbols.length > 0 && (
            <div className="row">
              <span className="muted">候选与自选</span>
              {[...new Set(symbols)].slice(0, 6).map((c) => (
                <button key={c} onClick={() => choose(c, 'buy')}>
                  {ds?.names?.[c] || c}
                </button>
              ))}
            </div>
          )}
          <div className="settings">
            <label>
              名称或代码
              <input
                list="symbols"
                aria-label="交易股票"
                placeholder="输入代码或名称"
                value={code}
                onChange={(e) =>
                  choose(e.target.value.trim().toUpperCase(), side)
                }
              />
              <datalist id="symbols">
                {matched?.map((c) => (
                  <option key={c} value={c}>
                    {ds?.names?.[c] || c}
                  </option>
                ))}
              </datalist>
            </label>
            <label>
              委托类型
              <select
                value={kind}
                onChange={(e) => {
                  type(e.target.value)
                  setPrice(ticket?.price || 0)
                }}
              >
                {Object.entries(types).map(([k, l]) => (
                  <option key={k} value={k}>
                    {l}
                  </option>
                ))}
              </select>
            </label>
            {kind !== 'market' && (
              <label>
                {kind === 'limit' ? '限价' : '触发价'}
                <input
                  type="number"
                  min="0.001"
                  step="0.001"
                  value={price}
                  onChange={(e) => setPrice(+e.target.value)}
                />
              </label>
            )}
            <label>
              委托股数
              <input
                type="number"
                step={lot}
                min={lot}
                value={shares}
                onChange={(e) => size(+e.target.value)}
              />
            </label>
          </div>
          {ticket && (
            <div className="row">
              <button className="plain" onClick={() => open(code)}>
                {ticket.name || code} · 收盘 {ticket.price.toFixed(3)}
              </button>
              <span className="muted">
                每手 {lot} 股 · {buying ? '预计可买' : '可卖'} {max} 股
              </span>
              {[1, 2, 4].map((v, i) => (
                <button
                  key={v}
                  disabled={!max}
                  onClick={() => size(Math.floor(max / v / lot) * lot)}
                >
                  {['全部', '一半', '1/4'][i]}
                </button>
              ))}
            </div>
          )}
          <div className="spread">
            <div className="muted">
              {reason ||
                '预计' +
                  (buying ? '支出 ' : '收入 ') +
                  money(amount + (buying ? fees : -fees)) +
                  ' · 含费用 ' +
                  money(fees)}
              <Help label="交易成本" />
            </div>
            <button
              className="primary"
              disabled={disabled || !!reason}
              onClick={() => {
                if (
                  !confirm(
                    d.name +
                      ' · ' +
                      d.date +
                      ' 提交虚拟委托？\n' +
                      code +
                      ' ' +
                      types[kind] +
                      (buying ? '买入' : '卖出') +
                      shares +
                      ' 股' +
                      (kind === 'market' ? '' : '，价格 ' + price) +
                      '。仅下一交易日开盘检查，未成交部分失效。',
                  )
                )
                  return
                action({
                  action: 'order',
                  codes: [code],
                  side,
                  shares,
                  kind,
                  price_limit: kind === 'market' ? undefined : price,
                })
                tab('委托')
              }}
            >
              {buying ? '模拟买入' : '模拟卖出'}
            </button>
          </div>
        </div>
      )}
      <div className="labTabs">
        {['持仓', '委托', '成交', '流水', '净值'].map((k) => (
          <button key={k} aria-pressed={section === k} onClick={() => tab(k)}>
            {k}
            {k === '委托' ? ' ' + d.pending.length : ''}
          </button>
        ))}
      </div>
      {section === '持仓' && (
        <>
          {!Object.keys(d.positions).length && (
            <p className="muted">
              暂无持仓。提交委托后推进下一交易日，再查看成交结果。
            </p>
          )}
          {book?.rev === d.rev && book.positions.length > 0 && (
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>标的</th>
                    <th>股数</th>
                    <th>均价</th>
                    <th>现价</th>
                    <th>市值</th>
                    <th>
                      浮动盈亏
                      <Help label="浮动盈亏" />
                    </th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {book.positions.map((x) => (
                    <tr key={x.code}>
                      <td>
                        <button onClick={() => open(x.code)}>
                          {x.name || x.code}
                        </button>
                      </td>
                      <td>{x.shares}</td>
                      <td>{money(x.cost)}</td>
                      <td>
                        {x.price}
                        {!x.quoted ? '（前收）' : ''}
                      </td>
                      <td>{money(x.value)}</td>
                      <td>{money(x.pnl)}</td>
                      <td>
                        <button
                          disabled={!active}
                          onClick={() => {
                            choose(x.code, 'sell')
                            size(x.shares)
                            document
                              .querySelector('.ticket')
                              ?.scrollIntoView({ block: 'center' })
                          }}
                        >
                          卖出持仓
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {section === '委托' && (
        <>
          {!d.pending.length && <p className="muted">暂无待撮合委托。</p>}
          {d.pending.map((o) => (
            <div className="order" key={o.code}>
              <strong>{o.code}</strong>
              <span>
                {types[o.kind || 'market']} {o.price_limit || ''} ·{' '}
                {o.side === 'buy' ? '买入' : '卖出'} {o.shares} 股
              </span>
              <button
                disabled={disabled}
                onClick={() => action({ action: 'cancel', codes: [o.code] })}
              >
                撤单
              </button>
            </div>
          ))}
          {d.pending.length > 1 && (
            <button
              onClick={() =>
                confirm('撤销全部未成交委托？') &&
                action({
                  action: 'cancel',
                  codes: d.pending.map((o) => o.code),
                })
              }
            >
              全部撤单
            </button>
          )}
        </>
      )}
      {['成交', '流水'].includes(section) && (
        <>
          <div className="spread">
            <input
              placeholder="筛选成交代码或名称"
              value={filter}
              onChange={(e) => search(e.target.value)}
            />
            <button
              onClick={() =>
                download(
                  JSON.stringify(records, null, 2),
                  d.id + '-events.json',
                )
              }
            >
              导出明细
            </button>
          </div>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  {[
                    '日期',
                    '标的',
                    '方向',
                    '状态',
                    '成交 / 委托',
                    '成交价',
                    '费用',
                    '资金变化',
                  ].map((k) => (
                    <th key={k}>{k}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {records.map((x, i) => (
                  <tr key={i}>
                    <td>{x.date}</td>
                    <td>
                      <button className="plain" onClick={() => open(x.code)}>
                        {x.code}
                      </button>
                    </td>
                    <td>{x.side === 'buy' ? '买' : '卖'}</td>
                    <td>{x.status}</td>
                    <td>
                      {x.filled}/{x.shares}
                    </td>
                    <td>{x.price || '—'}</td>
                    <td>{x.costs == null ? '—' : money(x.costs)}</td>
                    <td>{x.cash_delta == null ? '—' : money(x.cash_delta)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!records.length && <p className="muted">暂无匹配记录。</p>}
          </div>
        </>
      )}
      {section === '净值' && (
        <>
          <Plot a={d.curve} b={d.shadow?.curve} />
          <button
            onClick={() => download(JSON.stringify(d, null, 2), d.id + '.json')}
          >
            导出账户记录
          </button>
        </>
      )}
    </section>
  )
}
