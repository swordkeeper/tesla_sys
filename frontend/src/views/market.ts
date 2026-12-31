import type { IndexQuote, IndexSnapshot } from '../api/client'

export function signed(value: number) {
  return (value > 0 ? '+' : '') + value.toFixed(2)
}

export function tone(value: number) {
  return value > 0 ? 'up' : value < 0 ? 'down' : 'flat'
}

export function tradingTime(minute: number) {
  const t = 570 + minute + (minute > 120 ? 90 : 0)
  return [Math.floor(t / 60), t % 60].map(n => String(n).padStart(2, '0')).join(':')
}

export function points(value: number | null) {
  return value === null ? '—' : value.toFixed(2)
}

export function percent(value: number | null) {
  return value === null ? '—' : signed(Number(value.toFixed(2))) + '%'
}

// 仅固定卡片顺序与首屏占位名称。行情和分时点全部来自通达信。
const indices = [
  ['880008.SH', '全A等权'], ['000001.SH', '上证指数'], ['399001.SZ', '深证成指'],
  ['399006.SZ', '创业板指'], ['000688.SH', '科创50'],
]

export function indexCards(quotes: IndexQuote[], minute: number | null = null) {
  return indices.map(([symbol, name]) => {
    const quote = quotes.find(q => q.symbol === symbol)
    return indexSeries(quote ?? {
      symbol, name, point: null, previous: null, change_pct: null,
      open: null, high: null, low: null, prices: [],
    }, minute)
  })
}

export interface IndexDisplay {
  cards: ReturnType<typeof indexCards>
  date: string | null
  auction?: boolean
  updatedAt?: string
  selected: number
  stale: boolean
  liveMinute: number | null
}

// 快照点只标在实际读取时刻，不写入分钟收盘序列。沪深交易时间固定为东八区。
export function liveMinute(snapshot?: IndexSnapshot) {
  if (!snapshot?.live || snapshot.auction || !snapshot.trade_date) return null
  return tradingMinute(Date.parse(snapshot.updated_at), snapshot.trade_date)
}

export function tradingMinute(stamp: number, day?: string) {
  if (!Number.isFinite(stamp)) return null
  const local = new Date(stamp + 8 * 3600000)
  if (day && local.toISOString().slice(0, 10) !== day) return null
  const t = local.getUTCHours() * 60 + local.getUTCMinutes()
  const elapsed = (stamp % 60000) / 60000
  if (t >= 570 && t < 690) return t - 570 + elapsed
  if (t >= 780 && t < 900) return t - 660 + elapsed
  return null
}

// 只连接当前这根分钟线的起点。前一根收盘未到时保留独立的实时报价点。
export function liveTail(
  prices: (number | null)[], x: number | null, price: number | null,
  y: (value: number) => number, bottom: number,
) {
  if (x === null || price === null || !Number.isFinite(price) || price <= 0) return null
  const minute = Math.floor(x)
  const anchor = prices[minute]
  const end = x + ' ' + y(price).toFixed(2)
  let line = '', area = ''
  if (x > minute && anchor != null && Number.isFinite(anchor)) {
    const segment = minute + ' ' + y(anchor).toFixed(2) + 'L' + end
    line = 'M' + segment
    area = 'M' + minute + ' ' + bottom + 'L' + segment + 'V' + bottom + 'Z'
  }
  return { x, price, line, area, dot: 'M' + end + 'l0 0' }
}

// 竞价图只积累本页收到的真实涨跌幅。同一时刻不重复采样，未发布点位时也可画涨幅。
export type AuctionSample = { stamp: number, x: number, value: number, time: string, start: boolean }
export function sampleAuction(
  previous: AuctionSample[] = [], updated: string | null | undefined, value: number | null,
) {
  if (!updated || value === null || !Number.isFinite(value)) return previous
  const stamp = Date.parse(updated)
  const elapsed = stamp % 86400000 - 75 * 60000 // 东八区 09:15
  if (!(elapsed >= 0 && elapsed < 900000)) return previous
  const last = previous[previous.length - 1]
  if (last && stamp <= last.stamp) return previous
  const x = elapsed / 900000 * 240
  const time = new Date(stamp + 8 * 3600000).toISOString().slice(11, 19)
  const start = !last || stamp - last.stamp >= 45000
  const samples = last && Math.floor(stamp / 86400000) !== Math.floor(last.stamp / 86400000) ? [] : previous
  return [...samples, { stamp, x, value, time, start }]
}

export function auctionPlot(samples: AuctionSample[] = [], bottom = 100) {
  const values = samples.map(s => s.value)
  const low = Math.min(...values), high = Math.max(...values)
  const center = values.length ? (high + low) / 2 : 0
  const range = Math.max(.02, (high - low) * .58)
  const y = (v: number) => (1 - (v - center) / range) * bottom / 2
  const levels = values.length ? [1, .5, 0, -.5, -1].map(f => center + f * range) : []
  let line = '', area = ''
  for (const [i, sample] of samples.entries()) {
    const point = sample.x + ' ' + y(sample.value).toFixed(2)
    const end = !samples[i + 1] || samples[i + 1].start
    line += (sample.start ? 'M' : 'L') + point
    if (sample.start && end) line += 'l0 0'
    area += (sample.start ? 'M' + sample.x + ' ' + bottom : '') + 'L' + point + (end ? 'V' + bottom + 'Z' : '')
  }
  const last = samples[samples.length - 1]
  const tail = last ? { x: last.x, price: last.value, dot: 'M' + last.x + ' ' + y(last.value) + 'l0 0' } : null
  return { line, area, levels, y, tail, time: last?.time }
}

function indexSeries(quote: IndexQuote, minute: number | null) {
  const history = quote.prices.map((price, i) => minute === null || i <= minute ? price : null)
  if (minute !== null && history[0] == null && quote.open !== null) history[0] = quote.open
  quote = { ...quote, prices: history }
  const previous = quote.previous
  const minutes: number[] = []
  let sum = 0
  const means = quote.prices.map((price, i) => {
    if (price === null) return null
    minutes.push(i)
    sum += price
    return sum / minutes.length
  })
  const prices = quote.prices.filter((p): p is number => p !== null)
  if (quote.point !== null) prices.push(quote.point)
  // 有昨收时以昨收为中线。缺少昨收时只显示点位，避免把首笔价格当作基准。
  const center = previous ?? (prices.length ? (Math.min(...prices) + Math.max(...prices)) / 2 : 0)
  const range = Math.max(.02, ...prices.map(p => Math.abs(p - center))) * 1.08
  const y = (price: number) => 50 - (price - center) * 50 / range
  const change = (price: number | null) => price !== null && previous && previous > 0
    ? (price - previous) / previous * 100 : null
  const levels = prices.length ? [1, .5, 0, -.5, -1].map(f => center + f * range) : []

  // 每段单独闭合填充，保留缺口与未交易的时间。孤立的有效分钟绘制为一个点。
  function path(values: (number | null)[]) {
    let line = '', area = ''
    for (const i of minutes) {
      const start = values[i - 1] == null
      const end = values[i + 1] == null
      const point = i + ' ' + y(values[i]!).toFixed(2)
      line += (start ? 'M' : 'L') + point
      if (start && end) line += 'l0 0'
      area += (start ? 'M' + i + ' 100' : '') + 'L' + point + (end ? 'V100Z' : '')
    }
    return { line, area }
  }
  return {
    ...quote, ...path(quote.prices), y, change, levels, minutes, means,
    average: path(means).line, last: minutes.length ? minutes[minutes.length - 1] : null,
  }
}
