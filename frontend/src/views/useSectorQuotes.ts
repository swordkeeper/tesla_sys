import { computed, ref, shallowRef, watch, type Ref } from 'vue'
import { api, cacheStamp, cacheStatus, marketPause, pauseMarket, type Sector, type SectorMember, type SectorQuotes } from '../api/client'
import { sampleAuction, tradingMinute, type AuctionSample } from './market'

type Changes = Record<string, number | undefined>
type Limits = SectorQuotes['limits']
export type LivePrice = { minute: number, price: number, open?: number, expires: number }

// 北京时间 09:15 起进入当日集合竞价，之前可能仍是上个交易日的收盘数据。
const session = (stamp: number) => Math.floor((stamp - 75 * 60000) / 86400000)

function marketOf(symbol: string) {
  if (/\.(SH|SZ|BJ)$/.test(symbol)) return 'CN'
  if (/\.H[KI]$/.test(symbol)) return 'HK'
  if (symbol.endsWith('.US')) return 'US'
}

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

// 路由切回也沿用同一个刷新时钟和已读的报价，避免重新挂载时再查一轮。
export const refreshInterval = 30000
let nextRefreshAt = 0
let lastRead = ''
let auction = false
let lineSession = session(Date.now())
const failures = new Set<string>()
const changes = shallowRef<Changes>({})
const speeds = shallowRef<Changes>({})
const limits = shallowRef<Limits>({})
const localCache = ref(false)
const auctionReference = ref(false)
const asOf = shallowRef<Record<string, number>>({})
const intraday = shallowRef<SectorQuotes['intraday']>({})
const livePrices = shallowRef<Record<string, LivePrice>>({})
const auctionSamples = shallowRef<Record<string, AuctionSample[]>>({})

export function useSectorQuotes(
  boards: Ref<Sector[]>, visible: Ref<{ rows: SectorMember[] }[]>,
  pageVisible: Ref<boolean>, error: Ref<string>,
  chartSymbols: Ref<string[]>,
) {
  const cacheLabel = computed(() => localCache.value ? cacheStatus(Math.max(0, ...Object.values(asOf.value))) : '')
  const quoteStatus = ref('')
  const members = computed(() => boards.value.map(board => ({
    code: board.code, symbols: new Set(board.members.map(m => m.symbol)),
  })))
  const stats = computed(() => Object.fromEntries(members.value.map(({ code, symbols }) =>
    [code, summarize(symbols, changes.value, limits.value)])))
  const symbols = computed(() => [...new Set(members.value.flatMap(item => [...item.symbols]))])
  const priority = computed(() => {
    const all = new Set(symbols.value)
    const charts = new Set(chartSymbols.value)
    const top = visible.value.flatMap(b => b.rows.slice(0, 30))
    const rest = visible.value.flatMap(b => b.rows.slice(30))
    const shown = new Set([...charts, ...top.map(m => m.symbol), ...rest.map(m => m.symbol)])
    return [...new Set([...shown, ...all])].filter(s => all.has(s)).map(symbol => {
      const market = marketOf(symbol)
      return { symbol, market, chart: market === 'CN' && charts.has(symbol) }
    }).filter(item => item.market)
  })
  const refreshRequest = ref(0)
  let forceNext = false
  function clearCharts() {
    intraday.value = {}
    livePrices.value = {}
    auctionSamples.value = {}
  }
  function clearQuotes() {
    auction = false
    auctionReference.value = false
    lastRead = ''
    clearCharts()
    failures.clear()
    changes.value = {}
    speeds.value = {}
    limits.value = {}
    asOf.value = {}
    for (const s of symbols.value) {
      if (!marketOf(s)) changes.value[s] = undefined
    }
  }
  function checkSession(now: number) {
    if (lineSession === session(now)) return
    lineSession = session(now)
    clearQuotes()
  }
  function resetQuotes() {
    forceNext = true
    refreshRequest.value++
  }
  // 同批所有股票都保留最近的真实快照，展开、滚动时直接复用。过期计时不触发行情请求。
  watch([livePrices, pageVisible], ([prices], _, onCleanup) => {
    const now = Date.now()
    const active = Object.entries(prices).filter(([, p]) => p.expires > now)
    if (active.length !== Object.keys(prices).length) {
      livePrices.value = Object.fromEntries(active)
      return
    }
    if (!active.length) return
    const expires = Math.min(...active.map(([, p]) => p.expires))
    const timer = window.setTimeout(() => {
      livePrices.value = Object.fromEntries(Object.entries(livePrices.value).filter(([, p]) => p.expires > Date.now()))
    }, Math.max(0, expires - Date.now()))
    onCleanup(() => window.clearTimeout(timer))
  }, { immediate: true })
  function updateLive(batch: string[], result?: SectorQuotes) {
    if (marketOf(batch[0]) !== 'CN') return
    if (auction && result) {
      const samples = { ...auctionSamples.value }
      for (const s of batch) {
        if (localCache.value && (!asOf.value[s] || !Number.isFinite(result.quotes[s]))) delete samples[s]
        else samples[s] = sampleAuction(samples[s], localCache.value ? result.as_of?.[s] : result.updated_at, result.quotes[s])
      }
      auctionSamples.value = samples
      return
    }
    const next = { ...livePrices.value }
    const stamp = result?.updated_at ? Date.parse(result.updated_at) : NaN
    const minute = result?.live && !auction ? tradingMinute(stamp) : null
    const now = Date.now()
    // 午休、收盘或超过 35 秒没有新快照就停止绘制。
    const end = minute !== null && minute < 120 ? 120 : 240
    const expires = stamp + Math.min(35000, (end - (minute ?? 0)) * 60000)
    for (const s of batch) {
      const price = result?.prices?.[s]
      const open = result?.opens?.[s]
      if (minute !== null && stamp <= now && now < expires
          && price && Number.isFinite(price) && price > 0) {
        next[s] = { minute, price, open: open && Number.isFinite(open) && open > 0 ? open : undefined, expires }
      } else delete next[s]
    }
    livePrices.value = next
  }

  // 目录变化只清理离开的成员。滚动、筛选和切换板块均等到下一轮再读取。
  watch(symbols, list => {
    const current = new Set(list)
    for (const s of current) if (!marketOf(s)) changes.value[s] = undefined
    for (const s of failures) if (!current.has(s)) failures.delete(s)
    for (const record of [changes.value, speeds.value, limits.value, intraday.value, asOf.value, livePrices.value, auctionSamples.value]) {
      for (const s of Object.keys(record)) if (!current.has(s)) delete record[s]
    }
  })
  const ready = computed(() => symbols.value.some(s => marketOf(s)))
  watch([pageVisible, ready, refreshRequest], ([shown, available], _, onCleanup) => {
    checkSession(Date.now())
    if (marketPause.value) clearQuotes()
    if (!available) {
      quoteStatus.value = symbols.value.length ? '暂无行情' : error.value ? '等待板块目录' : ''
      return
    }
    if (!shown) {
      quoteStatus.value = lastRead ? '已暂停刷新 · 显示上次行情' : '已暂停刷新'
      return
    }
    const controller = new AbortController()
    let timer: number | undefined
    function status() {
      const count = symbols.value.length
      const read = Object.keys(changes.value).length
      if (marketPause.value) {
        quoteStatus.value = marketPause.value.reason
      } else if (localCache.value) {
        const missing = count - Object.keys(asOf.value).length
        quoteStatus.value = cacheLabel.value + ' · 非实时 · 缺失 ' + missing + ' / ' + count + ' 只'
          + (failures.size ? ' · ' + failures.size + ' 只读取失败' : '')
      } else if (failures.size) {
        quoteStatus.value = failures.size + ' 只更新失败，' + (lastRead ? '保留上次行情，' : '') + '稍后重试'
      } else if (read < count) {
        quoteStatus.value = read ? '正在读取 ' + read + ' / ' + count : '正在获取行情…'
      } else {
        const missing = symbols.value.filter(s => changes.value[s] === undefined).length
        quoteStatus.value = missing === count ? '暂无行情'
          : '行情更新 ' + new Date(lastRead).toLocaleString('zh-CN', { hour12: false })
            + (missing ? ' · ' + missing + ' 只暂无行情' : '')
      }
      if (auction) quoteStatus.value = (auctionReference.value ? '竞价参考 · ' : '集合竞价 · ') + quoteStatus.value
    }
    function schedule() {
      if (controller.signal.aborted) return
      const wake = Math.max(nextRefreshAt, marketPause.value?.retryAt ?? 0)
      timer = window.setTimeout(fetchQuotes, Math.max(0, wake - Date.now()))
    }
    async function fetchQuotes() {
      if (controller.signal.aborted || document.hidden) return
      const force = forceNext
      forceNext = false
      const now = Date.now()
      // 无论数据为空、请求失败或页面切走，都从本轮启动时计时。点击刷新重置时钟。
      nextRefreshAt = now + refreshInterval
      checkSession(now)
      // 后端共享快照已含涨速。同一市场合批，仅将屏内需要额外查询分时的股票单列。
      type Batch = { symbols: string[], chart: boolean }
      const batches: Batch[] = []
      const tails = new Map<string, Batch>()
      for (const item of priority.value) {
        const { symbol, market, chart } = item
        const key = market + (chart ? 'chart' : 'price')
        let batch = tails.get(key)
        if (!batch || batch.symbols.length >= 400) {
          batch = { symbols: [], chart }
          batches.push(batch)
          tails.set(key, batch)
        }
        batch.symbols.push(symbol)
      }

      for (const { symbols: batch, chart } of batches) {
        let result: SectorQuotes
        try {
          result = await api.sectorQuotes(batch, controller.signal, true, chart, force)
          if (!result.local_cache && marketOf(batch[0]) === 'CN' && result.updated_at &&
              session(Date.parse(result.updated_at)) !== session(Date.now())) {
            throw new Error('行情日期已切换')
          }
          // 正常休市会告知下一次开盘时间。整批失败且没有调度信息时，退避重试。
          if (!result.local_cache && !result.live && result.next_refresh_in == null && !Object.keys(result.quotes).length) {
            throw new Error('未取得行情和下次刷新时间')
          }
        } catch (error) {
          if (controller.signal.aborted) return
          if (pauseMarket(error)) {
            // 所有板块共用授权。首批未恢复就停止本轮，避免逐批重试。
            localCache.value = false
            clearQuotes()
            break
          }
          updateLive(batch)
          for (const s of batch) failures.add(s)
          status()
          continue
        }
        if (controller.signal.aborted) return
        marketPause.value = undefined
        if (localCache.value !== !!result.local_cache) {
          clearQuotes()
          localCache.value = !!result.local_cache
        }
        if (!localCache.value && result.updated_at && (!lastRead || Date.parse(result.updated_at) > Date.parse(lastRead))) {
          lastRead = result.updated_at
        }
        const received = Date.now()
        checkSession(received)
        if (localCache.value) {
          if (auction !== !!result.auction) {
            clearQuotes()
            auctionReference.value = auction = !!result.auction
          }
          const stamps = { ...asOf.value }
          for (const s of batch) {
            const stamp = cacheStamp(result.as_of?.[s], received)
            // 无可靠昨收时仍可展示实际缓存时刻、价位和分时，涨跌幅留空。
            if (stamp && (result.prices?.[s] > 0 || Number.isFinite(result.quotes[s]))) stamps[s] = stamp
            else delete stamps[s]
          }
          asOf.value = stamps
          if (auction) updateLive(batch, result)
        } else if (marketOf(batch[0]) === 'CN') {
          if (auction !== !!result.auction) {
            auction = !!result.auction
            clearCharts()
          }
          updateLive(batch, result)
        }
        if (!auction && marketOf(batch[0]) === 'CN') {
          // include_intraday 仅决定额外查询范围，普通批次也可带回当日已有分钟线。
          const lines = { ...intraday.value }
          for (const s of batch) {
            if (localCache.value && !asOf.value[s]) {
              delete lines[s]
              continue
            }
            const series = result.intraday?.[s]
            if (series?.some(p => p != null && Number.isFinite(p) && p > 0)) lines[s] = series
            const open = result.opens?.[s]
            if (open > 0 && Number.isFinite(open) && lines[s]?.[0] == null) {
              lines[s] = [open, ...(lines[s]?.slice(1) ?? [])]
            }
          }
          intraday.value = lines
        }
        const values = { ...changes.value }
        const speeds3m = { ...speeds.value }
        const flags = { ...limits.value }
        for (const s of batch) {
          failures.delete(s)
          values[s] = Number.isFinite(result.quotes[s]) && (!localCache.value || asOf.value[s])
            ? result.quotes[s] : undefined
          const value = result.speed_3m?.[s]
          speeds3m[s] = Number.isFinite(value) ? value : undefined
          if (!localCache.value && result.limits[s]) flags[s] = result.limits[s]
          else delete flags[s]
        }
        changes.value = values
        speeds.value = speeds3m
        limits.value = flags
        status()
      }
      status()
      // 一轮超过 30 秒时不补发积压请求。
      if (Date.now() >= nextRefreshAt) nextRefreshAt = Date.now() + refreshInterval
      schedule()
    }
    status()
    if (forceNext) void fetchQuotes()
    else schedule()
    onCleanup(() => {
      window.clearTimeout(timer)
      controller.abort()
    })
  }, { immediate: true })

  return { changes, speeds, intraday, livePrices, auctionSamples, limits, quoteStatus, stats, resetQuotes,
    localCache, asOf, cacheLabel, auctionReference }
}
