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

// 前端示例数据，沿用原指数快照。各卡片和大图共用一组模拟涨跌幅，末点与快照一致。
function mockIndex(name: string, point: number, step: number, anchors: number[], seed: number) {
  const change = anchors[anchors.length - 1]
  const previous = point / (1 + change / 100)
  const values = Array.from({ length: 241 }, (_, i) => {
    if (i === 240) return change
    const x = i / 240 * (anchors.length - 1)
    const k = Math.floor(x)
    const trend = anchors[k] + (anchors[k + 1] - anchors[k]) * (x - k)
    const t = i + seed
    const ripple = Math.sin(t * 1.75) + Math.cos(t * .73) + Math.sin(t * 2.98) * .6 + Math.cos(t * .31)
    return trend + ripple * step * .058
  })
  let sum = 0
  const means = values.map((v, i) => (sum += v) / (i + 1))
  const top = change > 0 ? 3 * step : step
  const y = (v: number) => (top - v) * 25 / step
  const line = (series: number[]) =>
    series.map((v, i) => (i ? 'L' : 'M') + i + ' ' + y(v).toFixed(2)).join(' ')
  const levels = Array.from({ length: 5 }, (_, i) => Number((top - step * i).toFixed(2)))
  const quote = (v: number) => (previous * (1 + v / 100)).toFixed(2)
  return { name, point, change, values, means, line: line(values), average: line(means), levels, quote, y }
}

export const indexes = [
  mockIndex('全A指数', 1780.25, .2, [
    -.04, .09, .04, .14, .21, .14, .19, .12, .03, .07, .02, .13, .10, .18, .17,
    .31, .26, .36, .41, .35, .38, .29, .26, .33, .30, .40, .42, .39, .51, .43, .48,
  ], 2),
  mockIndex('上证指数', 3412.56, .25, [
    .07, -.08, .13, .04, .16, .31, .25, .39, .31, .24, .16, .29, .19,
    .29, .34, .31, .46, .41, .51, .43, .57, .62, .55, .48, .54, .62,
  ], 40),
  mockIndex('深证成指', 10980.34, .35, [
    -.15, -.04, .23, .11, .34, .51, .31, .47, .37, .28, .44, .39, .33, .46,
    .54, .78, .67, .74, .62, .82, .77, .88, .72, .79, .84,
  ], 71),
  mockIndex('创业板指', 2287.11, .2, [
    .06, .01, .10, .02, -.04, .01, -.11, -.18, -.12, -.23, -.09, -.15,
    -.23, -.20, -.31, -.28, -.39, -.37, -.51, -.46, -.42, -.29, -.33, -.26, -.35,
  ], 36),
  mockIndex('科创50', 1024.77, .45, [
    .06, .24, .11, .16, .41, .54, .45, .28, .37, .53, .48, .71, .62,
    .83, .86, .78, .61, .72, .67, .91, .84, 1.08, .99, 1.04, 1.12,
  ], 4),
]
