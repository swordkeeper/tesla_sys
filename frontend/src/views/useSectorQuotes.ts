import { computed, ref, shallowRef, watch, type Ref } from 'vue'
import { api, type Sector, type SectorMember, type SectorQuotes } from '../api/client'

type Changes = Record<string, number | undefined>
type Limits = SectorQuotes['limits']

// 始终以完整成分为准。首轮所有成员都已查询后才显示均值，缺报价不当成平盘。
function summarize(symbols: Set<string>, changes: Changes, limits: Limits) {
  let sum = 0, up = 0, down = 0, count = 0
  for (const symbol of symbols) {
    if (!(symbol in changes)) return undefined
    const change = changes[symbol]
    if (change === undefined) continue
    count++
    // 个股百分比保留两位小数。用整数相加，正负均按四舍五入显示。
    sum += Math.round(change * 100)
    if (limits[symbol] === 1) up++
    if (limits[symbol] === -1) down++
  }
  const average = count ? Math.sign(sum) * Math.round(Math.abs(sum) / count) / 100 : undefined
  return { average, up, down, count, total: symbols.size }
}

export function useSectorQuotes(
  boards: Ref<Sector[]>, visible: Ref<{ rows: SectorMember[] }[]>,
  refreshing: Ref<boolean>, pageVisible: Ref<boolean>, error: Ref<string>,
  chartSymbols: Ref<string[]>,
) {
  const changes = shallowRef<Changes>({})
  const speeds = shallowRef<Changes>({})
  const intraday = shallowRef<SectorQuotes['intraday']>({})
  const limits = shallowRef<Limits>({})
  const quoteStatus = ref('')
  const members = computed(() => boards.value.map(board => ({
    code: board.code, symbols: new Set(board.members.map(m => m.symbol)),
  })))
  const stats = computed(() => Object.fromEntries(members.value.map(({ code, symbols }) =>
    [code, summarize(symbols, changes.value, limits.value)])))
  const symbols = computed(() => [...new Set(members.value.flatMap(item => [...item.symbols]))])
  const displayed = computed(() => {
    // 先填满每个可见板块的首屏，再处理需要向下滚动才能看到的成员。
    const top = visible.value.flatMap(b => b.rows.slice(0, 30))
    const rest = visible.value.flatMap(b => b.rows.slice(30))
    return [...new Set([...top, ...rest].map(m => m.symbol))]
  })
  // 搜索、调序和切换视图仅改变查询优先级，不能清空已经收到的行情。
  const universe = computed(() => symbols.value.slice().sort().join('\n'))
  watch([refreshing, pageVisible, universe], ([busy, shown], _, onCleanup) => {
    changes.value = {}
    speeds.value = {}
    intraday.value = {}
    limits.value = {}
    quoteStatus.value = busy ? '等待板块刷新' : ''
    if (busy || !shown || !symbols.value.length) return
    if (error.value) {
      quoteStatus.value = '行情暂不可用'
      return
    }
    const controller = new AbortController()
    const due = new Map(symbols.value.map(s => [s, 0]))
    const chartDue = new Map<string, number>()
    let timer: number | undefined
    let first = true
    // speeds 中没有键表示只读过批量报价。已请求但暂无涨速的键值为 undefined。
    const needsSpeed = (s: string) => due.has(s) && !(s in speeds.value)
    const needsChart = (s: string, now: number) => due.has(s) && (chartDue.get(s) ?? 0) <= now
    const stopWatching = watch([displayed, chartSymbols], ([rows, charts]) => {
      if (timer === undefined || (!rows.some(needsSpeed) && !charts.some(s => needsChart(s, Date.now())))) return
      window.clearTimeout(timer)
      timer = window.setTimeout(fetchQuotes, 100)
    })
    quoteStatus.value = '正在获取行情…'
    async function fetchQuotes() {
      timer = undefined
      const now = Date.now()
      const pending = new Set(symbols.value.filter(s => (due.get(s) ?? 0) <= now))
      let lastRead: string | null = null
      while (true) {
        // 请求期间也可能切换板块。盘后无需等下一次开市就能补齐新展示的涨速。
        const charts = chartSymbols.value.filter(s => needsChart(s, now))
        const includeIntraday = charts.length > 0
        const priority = includeIntraday ? charts : displayed.value.filter(s => pending.has(s) || needsSpeed(s))
        const includeSpeed = priority.length > 0
        const batch = (includeSpeed ? priority : [...pending]).slice(0, includeIntraday ? 48 : 100)
        if (!batch.length) break
        let result: SectorQuotes
        try {
          result = await api.sectorQuotes(batch, controller.signal, includeSpeed, includeIntraday)
        } catch {
          if (controller.signal.aborted) return
          quoteStatus.value = '行情更新失败'
          changes.value = {}
          speeds.value = {}
          intraday.value = {}
          chartDue.clear()
          limits.value = {}
          due.forEach((_, s) => due.set(s, 0))
          first = true
          timer = window.setTimeout(fetchQuotes, 15000)
          return
        }
        if (controller.signal.aborted) return
        lastRead = result.updated_at ?? lastRead
        // 仅在对应市场开盘时反复读行情，避免境外市场开盘引发境内全量轮询。
        const next = result.live ? 5 : result.next_refresh_in ?? Infinity
        const wake = now + next * 1000
        if (includeIntraday) {
          // 简图每分钟最多读一次。即使没有分时数据也记下本次查询，防止反复请求。
          const refresh = result.live ? now - now % 60000 + 60000 : wake
          const lines = { ...intraday.value }
          for (const symbol of batch) {
            chartDue.set(symbol, refresh)
            if (result.intraday?.[symbol]) lines[symbol] = result.intraday[symbol]
            else delete lines[symbol]
          }
          intraday.value = lines
        }
        const values = { ...changes.value }
        const speeds3m = { ...speeds.value }
        const flags = { ...limits.value }
        for (const symbol of batch) {
          pending.delete(symbol)
          due.set(symbol, wake)
          const change = result.quotes[symbol]
          values[symbol] = Number.isFinite(change) ? change : undefined
          if (includeSpeed) {
            const speed = result.speed_3m?.[symbol]
            speeds3m[symbol] = Number.isFinite(speed) ? speed : undefined
          } else delete speeds3m[symbol]
          if (result.limits[symbol]) flags[symbol] = result.limits[symbol]
          else delete flags[symbol]
        }
        changes.value = values
        speeds.value = speeds3m
        limits.value = flags
        if (first && pending.size) {
          quoteStatus.value = '正在读取 ' + (due.size - pending.size) + ' / ' + due.size
        }
      }
      first = false
      const missing = symbols.value.filter(s => changes.value[s] === undefined).length
      if (missing === due.size) quoteStatus.value = '暂无行情'
      else if (lastRead) {
        quoteStatus.value = '行情更新 ' + new Date(lastRead).toLocaleString('zh-CN', { hour12: false })
        if (missing) quoteStatus.value += ' · ' + missing + ' 只暂无行情'
      }
      const wake = Math.min(...due.values())
      if (Number.isFinite(wake)) timer = window.setTimeout(fetchQuotes, Math.max(100, wake - Date.now()))
    }
    timer = window.setTimeout(fetchQuotes, 100)
    onCleanup(() => {
      stopWatching()
      window.clearTimeout(timer)
      controller.abort()
    })
  }, { immediate: true })

  return { changes, speeds, intraday, limits, quoteStatus, stats }
}
