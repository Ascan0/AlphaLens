import { describe, expect, it } from 'vitest'
import { explain } from './phrasing'
import { pct } from './types'

describe('核对用户看到的策略', () => {
  it('保留严格小于与包含边界两种口径', () => {
    const r = { metric: 'return', days: 10, value: 10, op: '<' }
    expect(explain(r, { return: '区间涨幅 %' })).toBe('近 10 日涨幅低于10%')
    expect(explain({ ...r, op: '<=' }, { return: '区间涨幅 %' })).toBe(
      '近 10 日涨幅不超过10%',
    )
  })
  it('否定突破时前高排除当日', () => {
    expect(explain({ metric: 'high', days: 20, value: 1, op: '<=' }, {})).toBe(
      '收盘价不超过此前 20 日最高价',
    )
  })
  it('展示市值的单位', () => {
    expect(
      explain(
        { metric: 'cap', days: 20, value: 100, op: '>' },
        { cap: '市值（亿元）' },
      ),
    ).toBe('市值高于100 亿元')
  })
  it('不把未到期或不可评价的表现显示为零', () => {
    expect(pct(null)).toBe('无样本')
    expect(pct(0)).toBe('0.00%')
  })
})
