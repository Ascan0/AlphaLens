import type { Rule } from './types'
const words: Record<string, string> = {
  '<': '低于',
  '<=': '不超过',
  '>': '高于',
  '>=': '至少为',
  '=': '等于',
}
export function explain(r: Rule, fields: Record<string, string>) {
  const m = r.metric
  const subject: Record<string, string> = {
    range: '近 ' + r.days + ' 日的区间振幅',
    return: '近 ' + r.days + ' 日涨幅',
    volume: '近 3 日均量与此前 20 日均量之比',
    high: '收盘价与此前 20 日最高价之比',
    ma: '收盘价与 ' + r.days + ' 日均价之比',
    draw: '距 ' + r.days + ' 日最高收盘价的幅度',
    strength: '20 日涨幅相对市场中位数的差值',
  }
  if (m === 'high' && r.value === 1)
    return '收盘价' + words[r.op] + '此前 20 日最高价'
  if (m === 'ma' && r.value === 1)
    return '收盘价' + words[r.op] + r.days + ' 日均价'
  const unit =
    m === 'cap'
      ? ' 亿元'
      : m === 'close'
        ? ' 元'
        : m === 'strength'
          ? ' 个百分点'
          : fields[m]?.includes('%')
            ? '%'
            : ''
  return (
    (subject[m] || fields[m]?.replace(/ %|（亿元）/, '') || m) +
    words[r.op] +
    r.value +
    unit
  )
}
