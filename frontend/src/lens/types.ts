export type Rule = { metric: string; op: string; value: number; days: number }
export type Example = { day: string; code: string; like: boolean }
export type Strategy = {
  rules: Rule[]
  join: string
  rank: string
  count: number
  cases: Example[]
  match: string
  shape_weight?: number
  penalty: number
}
export type Plan = {
  cash: number
  interval: number
  fee: number
  slip: number
  tax: number
  floor: number
  stop: number
}
export type Version = {
  name: string
  id: string
  asof: string
  source: string
  request: string
  plan: Plan
  strategy: Strategy
  history: number
  snapshot: string
}
export type Quote = {
  code: string
  price: number
  score: number
  values: (number | null)[]
  failed: number[]
  curve: number[]
}
export type Scan = {
  pair?: Quote[]
  matches: Quote[]
  excluded: Quote[]
  funnel: number[]
  trained: number
  total: number
}
export type Order = {
  code: string
  side: string
  shares: number
  signal: string
  status: string
  date?: string
  filled?: number
  price?: number
  cash_delta?: number
}
export type Curve = [string, number][]
export type Account = {
  id: string
  version: string
  rev: number
  source: string
  name: string
  mode: string
  state: string
  date: string
  drawdown: number
  cash: number
  positions: Record<string, { shares: number; buy_price: number }>
  pending: Order[]
  events: Order[]
  curve: Curve
}
export type Perf = {
  net: number
  curve: Curve
  drawdown: number
  events: Order[]
  hit: number | null
  picked: number
  evaluated: number
  realized: number | null
  stopped: boolean
  periods: {
    day: string
    picked: number
    evaluated: number
    hits: number
    codes: string[]
  }[]
}
export type Report = {
  a: Perf
  b: Perf
  interval?: number[]
  summary: string
  delta: number | null
  pairs: number
}
export type Library = {
  model: boolean
  fields: Record<string, string>
  versions: Version[]
  accounts: Account[]
}
export type Dataset = { codes: string[]; dates: string[]; snapshot: string }
export async function call<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(
    '/api/lens/' + path,
    body === undefined
      ? {}
      : {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Lens': '1' },
          body: JSON.stringify(body),
        },
  )
  if (!response.headers.get('content-type')?.includes('json'))
    throw Error('本地服务未就绪，请检查后端日志')
  const data = await response.json()
  if (!response.ok)
    throw Error(
      typeof data.detail === 'string'
        ? data.detail
        : data.detail?.[0]?.msg || '检查输入和数据连接',
    )
  return data
}
export const money = (n: number) =>
  n.toLocaleString('zh-CN', { maximumFractionDigits: 2 })
export const pct = (n: number | null) =>
  n == null ? '无样本' : (100 * n).toFixed(2) + '%'
export function download(text: string, name: string) {
  const url = URL.createObjectURL(
    new Blob([text], { type: 'text/plain;charset=utf-8' }),
  )
  const a = document.createElement('a')
  a.download = name
  a.href = url
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
