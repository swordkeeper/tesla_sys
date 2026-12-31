<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { ElMessage } from 'element-plus'
import Icon from '../Icon.vue'
import StockSparkline from './StockSparkline.vue'
import { api, cacheTime, type Sector, type SectorMember } from '../api/client'
import { refreshInterval, useSectorQuotes } from './useSectorQuotes'

const fixedCode = 'ZXG'
const boards = shallowRef<Sector[]>([{ code: fixedCode, name: '自选股', members: [] }])
const snapshotTime = ref<string | null>(null)
const updated = computed(() => snapshotTime.value
  ? new Date(snapshotTime.value).toLocaleString('zh-CN', { hour12: false }) : '')
const refreshing = ref(false)
const error = ref('')
const unsaved = ref(false)
const ordering = ref(false)
const removing = ref(false)
const pinnedCount = ref(1)
const locked = ref(false)
const pinned = computed(() => new Set(boards.value.slice(0, pinnedCount.value).map(b => b.code)))
const orderError = ref('')
const pageVisible = ref(!document.hidden)
let firstVisit = true
let request: AbortController | undefined
let directoryTimer: number | undefined
let retryAt = 0

function retryDirectory() {
  window.clearTimeout(directoryTimer)
  if (document.hidden || !error.value) return
  directoryTimer = window.setTimeout(() => sync(), Math.max(0, retryAt - Date.now()))
}

function showSnapshot(result: Awaited<ReturnType<typeof api.orderSectors>>, replaceMembers = false) {
  // 仅锁定、解锁或首行置顶时保留数据引用，避免触发重复行情请求。
  if (replaceMembers || snapshotTime.value !== result.updated || result.data.length !== boards.value.length
    || result.data.some((board, i) => board.code !== boards.value[i].code)) {
    boards.value = result.data
  }
  snapshotTime.value = result.updated
  pinnedCount.value = result.pinnedCount
  locked.value = result.locked
  unsaved.value = result.unsaved
  orderError.value = ''
}

async function read(mode: 'cached' | 'auto' | 'force', signal: AbortSignal) {
  const result = await api.sectors(mode, signal)
  if (signal.aborted) return
  if (!result) {
    if (mode !== 'cached') error.value = '暂未取得板块目录。'
    return
  }
  showSnapshot(result)
  error.value = result.stale ? '未能从通达信刷新板块。' : ''
}

// 目录出错时保留原名单和行情轮询。自动重试只读 auto，强制刷新仅由用户发起。
async function sync(manual = false) {
  if (document.hidden) return
  if (request) return
  if (!manual && error.value && Date.now() < retryAt) return retryDirectory()
  window.clearTimeout(directoryTimer)
  if (manual) resetQuotes()
  if (manual || !error.value || tagState.value === 'failed') loadTags()
  const controller = new AbortController()
  request = controller
  refreshing.value = true
  try {
    if (firstVisit) {
      firstVisit = false
      // 即使本地快照不可用，也尝试从通达信读取。
      await read('cached', controller.signal).catch(() => {})
    }
    if (!document.hidden && !controller.signal.aborted) await read(manual ? 'force' : 'auto', controller.signal)
  } catch (e) {
    if (controller.signal.aborted) return
    error.value = e instanceof Error && e.name === 'Error'
      ? e.message : '刷新失败，请检查通达信和本地服务。'
  } finally {
    refreshing.value = false
    request = undefined
    if (!controller.signal.aborted && error.value) {
      retryAt = Date.now() + refreshInterval
      retryDirectory()
    } else retryAt = 0
  }
}

function visibilityChanged() {
  closeStockMenu()
  pageVisible.value = !document.hidden
  if (pageVisible.value) sync()
  else {
    window.clearTimeout(directoryTimer)
    endDrag()
  }
}
onMounted(() => {
  sync()
  document.addEventListener('visibilitychange', visibilityChanged)
  document.addEventListener('scroll', closeStockMenu, true)
  window.addEventListener('resize', closeStockMenu)
})
onUnmounted(() => {
  window.clearTimeout(directoryTimer)
  document.removeEventListener('visibilitychange', visibilityChanged)
  document.removeEventListener('scroll', closeStockMenu, true)
  window.removeEventListener('resize', closeStockMenu)
  request?.abort()
  tagRequest?.abort()
  endDrag()
})

const boardQuery = ref('')
const memberQuery = ref('')
const selected = ref('')
const list = ref<HTMLElement>()
const grid = ref<HTMLElement>()
const orderBusy = computed(() => refreshing.value || ordering.value || removing.value || savingTag.value)
const canOrder = computed(() => !orderBusy.value && !locked.value && !boardQuery.value.trim() && boards.value.length > 2)
const dragging = ref(-1)
const insertion = ref(-1)
let dragY = 0
let scrollFrame = 0

const stockMenu = ref<HTMLElement>()
const removalDialog = ref<HTMLDialogElement>()
const removalError = ref('')
const target = shallowRef<{ code: string, board: string, symbol: string, name: string }>()
const tags = shallowRef<Record<string, string>>({})
const tagDialog = ref<HTMLDialogElement>()
const tagDraft = ref('')
const currentTag = computed(() => target.value ? tags.value[target.value.symbol] ?? '' : '')
const tagState = ref<'loading' | 'ready' | 'failed'>('loading')
const tagError = ref('')
const savingTag = ref(false)
let tagRequest: AbortController | undefined

async function loadTags() {
  if (tagDialog.value?.open) return
  tagRequest?.abort()
  const controller = new AbortController()
  tagRequest = controller
  tagState.value = 'loading'
  try {
    const result = await api.sectorTags(controller.signal)
    if (controller.signal.aborted) return
    tags.value = result
    tagState.value = 'ready'
  } catch {
    if (!controller.signal.aborted) tagState.value = 'failed'
  }
}

function editTag() {
  if (!target.value || tagState.value !== 'ready' || savingTag.value) return
  closeStockMenu()
  tagDraft.value = currentTag.value
  tagError.value = ''
  tagDialog.value?.showModal()
  nextTick(() => tagDialog.value?.querySelector('input')?.select())
}

function cancelTag() {
  if (savingTag.value) return
  tagDialog.value?.close()
  target.value = undefined
}

async function saveTag() {
  const item = target.value
  const text = tagDraft.value.trim()
  if (!item || !tagDialog.value?.open || request || savingTag.value || text === currentTag.value) return
  if (Array.from(text).length > 32) {
    tagError.value = '标签最多 32 个字符。'
    return
  }
  const controller = new AbortController()
  request = controller
  savingTag.value = true
  tagError.value = ''
  try {
    const result = await api.saveSectorTag(item.symbol, text, controller.signal)
    if (controller.signal.aborted) return
    tags.value = result
    tagDialog.value.close()
    target.value = undefined
    ElMessage.success(text ? '已保存标签。' : '已删除标签。')
  } catch (e) {
    if (controller.signal.aborted) return
    tagError.value = e instanceof Error && e.name === 'Error' ? e.message : '未能保存标签，请检查本地服务。'
  } finally {
    savingTag.value = false
    request = undefined
  }
}

function closeStockMenu() {
  if (stockMenu.value?.matches(':popover-open')) stockMenu.value.hidePopover()
}

function openStockMenu(event: MouseEvent, board: Sector, member: SectorMember) {
  const menu = stockMenu.value
  if (!menu || removalDialog.value?.open || tagDialog.value?.open) return
  if (orderBusy.value) return ElMessage.info('正在更新板块，请稍后操作。')
  // 多板同屏时右键所在列可能与左侧选中的板块不同。保存实际代码，不依赖行号。
  target.value = { code: board.code, board: board.name, symbol: member.symbol, name: member.name }
  menu.showPopover()
  const { width, height } = menu.getBoundingClientRect()
  menu.style.left = Math.max(4, Math.min(event.clientX, window.innerWidth - width - 4)) + 'px'
  menu.style.top = Math.max(4, Math.min(event.clientY, window.innerHeight - height - 4)) + 'px'
  menu.querySelector<HTMLButtonElement>('button:enabled')?.focus({ preventScroll: true })
}

function confirmRemoval() {
  closeStockMenu()
  if (!target.value || orderBusy.value) return
  if (error.value) return ElMessage.warning('请先刷新板块，确认通达信连接正常。')
  removalError.value = ''
  removalDialog.value?.showModal()
}

function cancelRemoval() {
  if (removing.value) return
  removalDialog.value?.close()
  target.value = undefined
}

async function removeStock() {
  const item = target.value
  if (!item || !removalDialog.value?.open || request || removing.value || removalError.value) return
  const current = boards.value.find(b => b.code === item.code)
  if (error.value || current?.name !== item.board || !current.members.some(m => m.symbol === item.symbol)) {
    removalError.value = '板块已变化或连接不可用，请刷新后重新核对。'
    return
  }
  const controller = new AbortController()
  request = controller
  removing.value = true
  try {
    const result = await api.removeSectorStock(item.code, item.board, item.symbol, controller.signal)
    if (controller.signal.aborted) return
    if (result.stale || result.data.find(b => b.code === item.code)?.members.some(m => m.symbol === item.symbol)) {
      throw new Error('未能确认删除结果，请先刷新板块并核对通达信。')
    }
    showSnapshot(result, true)
    removalDialog.value.close()
    target.value = undefined
    ElMessage.success(`已从「${item.board}」删除 ${item.name || item.symbol}，已同步通达信。`)
  } catch (e) {
    if (controller.signal.aborted) return
    removalError.value = e instanceof Error && e.name === 'Error'
      ? e.message : '未收到删除结果，请先刷新板块并核对通达信，避免重复操作。'
  } finally {
    removing.value = false
    request = undefined
  }
}

async function saveOrder(next: Sector[], count: number, lock: boolean) {
  if (orderBusy.value) return false
  ordering.value = true
  orderError.value = ''
  const controller = new AbortController()
  request = controller
  try {
    const codes = next.map(b => b.code)
    const result = await api.orderSectors(codes, codes.slice(0, count), lock, controller.signal)
    if (controller.signal.aborted) return false
    showSnapshot(result)
    return true
  } catch {
    orderError.value = '排序设置未能保存，已保留原设置。请刷新板块后重试。'
    return false
  } finally {
    ordering.value = false
    request = undefined
  }
}

async function moveBoard(from: number, to: number, keyboard = false) {
  if (!canOrder.value || from === to || from < 1 || to < 1 || to >= boards.value.length) return
  if ((from < pinnedCount.value) !== (to < pinnedCount.value)) return
  const next = boards.value.slice()
  const [moved] = next.splice(from, 1)
  next.splice(to, 0, moved)
  if (await saveOrder(next, pinnedCount.value, false) && keyboard) {
    await nextTick()
    const row = list.value?.children[to]?.querySelector<HTMLButtonElement>('.board-entry')
    row?.focus()
    row?.scrollIntoView({ block: 'nearest' })
  }
}

async function togglePin(board: Sector) {
  if (board.code === fixedCode || locked.value || orderBusy.value) return
  const wasPinned = pinned.value.has(board.code)
  const next = boards.value.filter(b => b.code !== board.code)
  const count = pinnedCount.value + (wasPinned ? -1 : 1)
  next.splice(wasPinned ? count : 1, 0, board)
  if (await saveOrder(next, count, false)) {
    await nextTick()
    const index = directory.value.findIndex(b => b.code === board.code)
    list.value?.children[index]?.scrollIntoView({ block: 'nearest' })
  }
}

function beginDrag(event: DragEvent, index: number) {
  if (!canOrder.value || index === 0 || !event.dataTransfer) return event.preventDefault()
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('application/x-tesla-sector', boards.value[index].code)
  dragging.value = index
}

// 以行中心为分界。拖至可视区域边缘时持续滚动，插入线随之移动。
function updateInsertion() {
  const el = list.value
  if (!el || !el.children[1]) return
  const bounds = el.getBoundingClientRect()
  const step = dragY < bounds.top + 56 ? -6 : dragY > bounds.bottom - 28 ? 6 : 0
  const before = el.scrollTop
  el.scrollTop += step
  // 首行自选股吸顶，以第一条随列表滚动的板块计算插入位置。
  const row = el.children[1].getBoundingClientRect()
  const slot = Math.max(1, Math.min(boards.value.length, 1 + Math.round((dragY - row.top) / row.height)))
  const across = dragging.value < pinnedCount.value ? slot > pinnedCount.value : slot < pinnedCount.value
  insertion.value = across ? -1 : slot
  scrollFrame = before === el.scrollTop ? 0 : window.requestAnimationFrame(updateInsertion)
}

function dragOver(event: DragEvent) {
  if (dragging.value < 0) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  dragY = event.clientY
  if (!scrollFrame) updateInsertion()
}

function clearInsertion(event?: DragEvent) {
  if (event?.relatedTarget && event.relatedTarget instanceof Node && list.value?.contains(event.relatedTarget)) return
  if (scrollFrame) window.cancelAnimationFrame(scrollFrame)
  scrollFrame = 0
  insertion.value = -1
}
function endDrag() {
  clearInsertion()
  dragging.value = -1
}
function drop(event: DragEvent) {
  if (dragging.value < 0) return
  event.preventDefault()
  const from = dragging.value
  const to = insertion.value
  endDrag()
  moveBoard(from, to > from ? to - 1 : to)
}

const match = (s: SectorMember, q: string) => s.name.toUpperCase().includes(q) || s.symbol.toUpperCase().includes(q)
const filtered = computed(() => {
  const q = boardQuery.value.trim().toUpperCase()
  return boards.value.filter(b => !q || b.name.toUpperCase().includes(q) || b.code.toUpperCase().includes(q)
    || b.members.some(s => match(s, q)))
})
// 搜索时保留固定入口，不把不匹配的自选股算作搜索结果。
const directory = computed(() => {
  const first = boards.value[0]
  return first?.code === fixedCode && filtered.value[0] !== first ? [first, ...filtered.value] : filtered.value
})
function selectBoard(code: string) {
  if (code === fixedCode && filtered.value[0]?.code !== code) boardQuery.value = ''
  selected.value = code
}
const active = computed(() => filtered.value.find(b => b.code === selected.value) ?? filtered.value[0])
const single = ref(false)
const gridWidth = ref(0)
const gridHeight = ref(0)
const capacity = computed(() => Math.max(1, Math.floor(gridWidth.value / (single.value ? 562 : 198))))
const headingHeight = 32
const labelHeight = 28
const minRowHeight = 68
const bodyHeight = computed(() => Math.max(0, gridHeight.value - headingHeight - labelHeight))
const rowsPerColumn = computed(() => Math.max(1, Math.floor(bodyHeight.value / minRowHeight)))
// 把一屏剩余的高度均分给各行，避免下一组股票在底部只露出半行。
const rowHeight = computed(() => Math.max(minRowHeight, bodyHeight.value / rowsPerColumn.value))
const scrollTop = ref(0)
function scrollRows(event: Event) {
  if (single.value) scrollTop.value = (event.currentTarget as HTMLElement).scrollTop
}
// 直接测量工具栏下方的网格，搜索栏换行、出现提示或切换板块时均能重新排版。
watch(grid, (el, _, onCleanup) => {
  if (!el) return
  const observer = new ResizeObserver(([entry]) => {
    gridWidth.value = entry.contentRect.width
    gridHeight.value = entry.contentRect.height
  })
  observer.observe(el)
  onCleanup(() => observer.disconnect())
})

watch(boardQuery, () => list.value?.scrollTo(0, 0))
watch(() => active.value?.code, code => {
  if (code && !boardQuery.value) selected.value = code
  memberQuery.value = ''
})
watch([memberQuery, single, () => active.value?.code], () => {
  scrollTop.value = 0
  grid.value?.querySelectorAll('.rows').forEach(el => el.scrollTo(0, 0))
})

function toggleView(code: string) {
  if (single.value) {
    single.value = false
    return
  }
  selected.value = code
  single.value = true
  nextTick(() => list.value?.querySelector('.board-entry[aria-pressed="true"]')?.scrollIntoView({ block: 'nearest' }))
}

const visible = computed(() => {
  const all = filtered.value
  if (!active.value) return []
  const start = all.indexOf(active.value)
  const count = single.value ? 1 : Math.min(all.length, capacity.value)
  const q = memberQuery.value.trim().toUpperCase()
  // 从所选板块开始，末尾接回目录开头，同屏内不重复。
  return Array.from({ length: count }, (_, i) => {
    const board = all[(start + i) % all.length]
    return { ...board, rows: q ? board.members.filter(s => match(s, q)) : board.members }
  })
})

const tracks = computed(() => {
  if (!single.value) return 1
  const count = visible.value[0]?.rows.length ?? 0
  return Math.max(1, Math.min(capacity.value, Math.ceil(count / rowsPerColumn.value)))
})
// 每屏从上到下填满一列再向右排，所有列排满后在下方接着排。DOM 保持通达信原序。
const positions = computed(() => {
  if (!single.value || !visible.value.length) return []
  const height = rowsPerColumn.value
  const width = tracks.value
  return visible.value[0].rows.map((_, i) => {
    const column = Math.floor(i / height)
    return {
      gridColumn: column % width + 1,
      gridRow: Math.floor(column / width) * height + i % height + 1,
    }
  })
})

const chartSymbols = computed(() => {
  if (!single.value || !visible.value.length || !bodyHeight.value) return []
  // 仅请求与可视区相交的行，包含滚动后上下两端露出的部分行。
  const start = scrollTop.value / rowHeight.value
  const end = start + bodyHeight.value / rowHeight.value
  const symbols = new Set<string>()
  const rows = visible.value[0].rows
  positions.value.forEach(({ gridRow }, i) => {
    if (gridRow > start + 1e-6 && gridRow - 1 < end - 1e-6) symbols.add(rows[i].symbol)
  })
  return [...symbols]
})
const chartRows = computed(() => new Set(chartSymbols.value))
const { changes, speeds, intraday, livePrices, auctionSamples, limits, quoteStatus, stats, resetQuotes,
  localCache, asOf, cacheLabel, auctionReference } = useSectorQuotes(
  boards, visible, pageVisible, error, chartSymbols,
)
defineExpose({ sync, updated, refreshing, error, unsaved, cacheLabel })

function formatChange(value?: number) {
  if (value === undefined || !Number.isFinite(value)) return '—'
  const rounded = Number(value.toFixed(2))
  return (rounded > 0 ? '+' : '') + rounded.toFixed(2) + '%'
}

function changeTone(value?: number) {
  const rounded = Number(value?.toFixed(2))
  return rounded > 0 ? 'up' : rounded < 0 ? 'down' : 'flat'
}

function boardTone(code: string) {
  const stat = stats.value[code]
  return { 'limit-up': (stat?.up ?? 0) >= 1, 'limit-down': (stat?.down ?? 0) >= 2 }
}

function boardTitle(board: Sector) {
  const stat = stats.value[board.code]
  const summary = stat?.count
    ? '平均涨跌幅 ' + formatChange(stat.average) + '（' + stat.count + '/' + stat.total + ' 只）'
      + (localCache.value ? ' · 本机缓存，未提供涨跌停' : ' · 涨停 ' + stat.up + ' · 跌停 ' + stat.down)
    : board.members.length + ' 只 · 暂无平均涨跌幅'
  return board.name + ' · ' + board.code + ' · ' + summary
}
</script>

<template>
  <div class="sectors">
    <section class="panel directory">
      <div class="panel-head">
        <h2>自定义板块</h2>
        <span class="total">{{ boardQuery ? filtered.length + '/' : '' }}{{ boards.length }}</span>
        <button class="icon-button lock" :disabled="orderBusy || !boards.length" :aria-pressed="locked"
          :title="locked ? '解除排序和置顶锁定' : '锁定排序和置顶'" :aria-label="locked ? '解锁板块顺序' : '锁定板块顺序'"
          @click="saveOrder(boards, pinnedCount, !locked)">
          <Icon :name="locked ? 'lock' : 'unlock'" :size="16" />
        </button>
        <button class="icon-button refresh" :disabled="orderBusy" :aria-busy="refreshing"
          title="立即刷新板块、成员和行情，行情每 30 秒自动刷新" aria-label="刷新自定义板块、成员和行情" @click="sync(true)">
          <Icon name="refresh" :size="16" />
        </button>
      </div>
      <label class="search">
        <Icon name="search" :size="15" />
        <input v-model="boardQuery" type="search" placeholder="搜索板块或股票" aria-label="搜索板块或股票" />
      </label>
      <p v-if="boardQuery.trim() && !locked" class="sort-note">清空搜索后可拖动排序</p>
      <div ref="list" class="list sector-quotes" @dragover="dragOver" @drop="drop" @dragleave="clearInsertion">
        <div v-for="(board, i) in directory" :key="board.code" class="board-row"
          :class="{ selected: board.code === active?.code, pinned: pinned.has(board.code), fixed: board.code === fixedCode,
            dragging: dragging === i, before: insertion === i, after: insertion === filtered.length && i === filtered.length - 1 }">
          <button class="board-entry" :aria-pressed="board.code === active?.code"
            :draggable="canOrder && board.code !== fixedCode" @dragstart="beginDrag($event, i)" @dragend="endDrag"
            @keydown.alt.up.prevent="moveBoard(i, i - 1, true)" @keydown.alt.down.prevent="moveBoard(i, i + 1, true)"
            :title="boardTitle(board) + (board.code === fixedCode ? ' · 固定在首位' : canOrder ? ' · 拖动或按 Alt + ↑ / ↓ 在组内排序' : '')" @click="selectBoard(board.code)">
            <i class="grip" aria-hidden="true"></i>
            <span class="board-name">{{ board.name }}</span>
            <small class="average" :class="[boardTone(board.code), changeTone(stats[board.code]?.average)]">
              {{ formatChange(stats[board.code]?.average) }}
            </small>
          </button>
          <span v-if="board.code === fixedCode" class="pin fixed-pin" title="通达信自选股，固定在首位" aria-label="固定在首位">
            <Icon name="lock" :size="13" />
          </span>
          <button v-else class="pin" :disabled="locked || orderBusy" :aria-pressed="pinned.has(board.code)"
            :aria-label="(pinned.has(board.code) ? '取消置顶' : '置顶') + board.name"
            :title="locked ? '板块顺序已锁定' : pinned.has(board.code) ? '取消置顶' : '置顶'"
            @click="togglePin(board)">
            <Icon name="pin" :size="14" :filled="pinned.has(board.code)" />
          </button>
        </div>
        <p v-if="!filtered.length" class="empty">
          {{ boardQuery ? '没找到匹配的板块' : updated ? '暂无自定义板块' : error ? '暂无已保存的板块' : '正在读取通达信…' }}
        </p>
      </div>
    </section>

    <section class="panel detail">
      <div v-if="error || unsaved || orderError || tagState === 'failed'" role="alert">
        <span v-if="error">{{ error }}{{ updated ? '沿用 ' + updated + ' 的板块名单，' : '' }}30 秒后自动重试。</span>
        <span v-if="unsaved">板块数据未能保存到本机，请检查磁盘空间和写入权限。</span>
        <span v-if="orderError">{{ orderError }}</span>
        <span v-if="tagState === 'failed'">标签读取失败，请刷新自定义板块后重试。</span>
      </div>
      <template v-if="active">
        <div class="controls panel-head">
          <div class="mode tabs" role="group" aria-label="展示方式">
            <button :aria-pressed="!single" @click="single = false"><Icon name="overview" :size="14" />多板同屏</button>
            <button :aria-pressed="single" @click="single = true"><Icon name="expand" :size="14" />单板展开</button>
          </div>
          <span v-if="quoteStatus" class="quote-status" :class="{ cached: localCache }">{{ quoteStatus }}</span>
          <label class="search">
            <Icon name="search" :size="15" />
            <input v-model="memberQuery" type="search" placeholder="筛选股票名称或代码" aria-label="在显示的板块内搜索股票名称或代码" />
          </label>
        </div>

        <div ref="grid" class="grid sector-quotes" :style="{ gridTemplateColumns: 'repeat(' + visible.length + ', minmax(0, 1fr))' }">
          <section v-for="board in visible" :key="board.code" class="column" :class="{ current: board.code === active.code }">
            <button class="heading" :class="{ expanded: single }" :title="boardTitle(board) + (single ? ' · 返回多板同屏' : ' · 单板展开')"
              @click="toggleView(board.code)">
              <strong class="board-name">{{ board.name }}</strong>
              <small class="average" :class="[boardTone(board.code), changeTone(stats[board.code]?.average)]">
                {{ formatChange(stats[board.code]?.average) }}
              </small>
              <Icon :name="single ? 'shrink' : 'expand'" :size="13" />
            </button>
            <div class="rows" :class="{ single }" :style="{ '--tracks': tracks }" @scroll.passive="scrollRows">
              <div v-if="board.rows.length" class="quote-heads">
                <div v-for="n in tracks" :key="n">
                  <span>名称</span>
                  <span>涨跌幅</span>
                  <span v-if="localCache" title="本机缓存的实际样本时刻，缺失时显示 —">缓存时刻</span>
                  <span v-else title="通达信独立行情的原生涨速，周期由数据服务提供。缺失时显示 —">涨速</span>
                  <span v-if="single" class="chart-label"
                    :title="localCache || Object.keys(auctionSamples).length ? undefined : '优先通达信分时，缺失分钟使用该分钟内最后收到的实时报价'">
                    {{ auctionReference ? '竞价参考' : localCache ? '缓存分时' : Object.keys(auctionSamples).length ? '竞价涨幅' : '分时简图' }}
                  </span>
                </div>
              </div>
              <ol v-if="board.rows.length" :aria-label="board.name + '，按通达信顺序排列'">
                <li v-for="(m, i) in board.rows" :key="i" :style="positions[i]" :title="(m.name || '暂无名称') + ' ' + m.symbol"
                  @contextmenu.prevent="openStockMenu($event, board, m)"
                  :class="{ hit: boardQuery.trim() && match(m, boardQuery.trim().toUpperCase()),
                    'limit-up': limits[m.symbol] === 1, 'limit-down': limits[m.symbol] === -1 }">
                  <div class="member-name">
                    <strong>{{ m.name || '暂无名称' }}</strong>
                    <span v-if="tags[m.symbol]" class="stock-tag" :title="tags[m.symbol]">{{ tags[m.symbol] }}</span>
                  </div>
                  <span class="change" :class="changeTone(changes[m.symbol])">
                    {{ formatChange(changes[m.symbol]) }}
                  </span>
                  <span v-if="localCache" class="change cache-time">{{ cacheTime(asOf[m.symbol]) }}</span>
                  <span v-else class="change" :class="changeTone(speeds[m.symbol])">
                    {{ formatChange(speeds[m.symbol]) }}
                  </span>
                  <StockSparkline v-if="single && chartRows.has(m.symbol)" :prices="intraday[m.symbol]" :live="livePrices[m.symbol]"
                    :auction="auctionSamples[m.symbol]" :tone="changeTone(changes[m.symbol])" />
                </li>
              </ol>
              <div v-else class="empty">
                <template v-if="board.members.length">
                  没有符合条件的股票
                  <button @click="memberQuery = ''">清除筛选</button>
                </template>
                <template v-else>暂无成员</template>
              </div>
            </div>
          </section>
        </div>
      </template>
      <div v-else class="empty">
        <Icon name="layers" :size="26" />
        {{ boardQuery ? '没有匹配的板块' : updated ? '暂无自定义板块' : error ? '请打开通达信并登录，然后点击板块旁的刷新按钮' : '正在读取自定义板块…' }}
      </div>
    </section>
    <div ref="stockMenu" popover="auto" class="stock-menu" role="menu" aria-label="股票操作" @contextmenu.prevent>
      <button role="menuitem" :disabled="tagState !== 'ready'" @click="editTag">
        {{ currentTag ? '编辑标签' : '打标签' }}
      </button>
      <button role="menuitem" class="remove-item" @click="confirmRemoval">从本板块删除</button>
    </div>
    <dialog ref="tagDialog" class="stock-dialog" aria-labelledby="tag-title" @cancel.prevent="cancelTag">
      <form @submit.prevent="saveTag">
        <h2 id="tag-title">{{ currentTag ? '编辑标签' : '打标签' }}</h2>
        <p v-if="target">{{ target.name || '暂无名称' }}（{{ target.symbol }}）</p>
        <input v-model="tagDraft" autofocus aria-label="股票标签" placeholder="最多 32 个字符" maxlength="32"
          :disabled="savingTag" />
        <p class="dialog-note">同一股票在所有板块中共用此标签。</p>
        <p v-if="tagError" role="alert">{{ tagError }}</p>
        <div class="dialog-actions">
          <button v-if="currentTag" type="button" class="clear-tag" :disabled="savingTag" @click="tagDraft = ''">清空</button>
          <button type="button" :disabled="savingTag" @click="cancelTag">取消</button>
          <button type="submit" :class="tagDraft.trim() ? 'save-tag' : 'remove-confirm'"
            :disabled="orderBusy || tagDraft.trim() === currentTag">
            {{ savingTag ? '正在保存…' : currentTag && !tagDraft.trim() ? '删除标签' : '保存标签' }}
          </button>
        </div>
      </form>
    </dialog>
    <dialog ref="removalDialog" class="stock-dialog" aria-labelledby="remove-title"
      aria-describedby="remove-detail remove-note" @cancel.prevent="cancelRemoval">
      <h2 id="remove-title">确认从本板块删除？</h2>
      <p v-if="target" id="remove-detail">
        将从「{{ target.board }}」（{{ target.code }}）删除
        <b>{{ target.name || '暂无名称' }}</b>（{{ target.symbol }}）。
      </p>
      <p id="remove-note" class="dialog-note">此操作将同步修改通达信中的该板块。</p>
      <p v-if="removalError" role="alert">{{ removalError }}</p>
      <div class="dialog-actions">
        <button autofocus :disabled="removing" @click="cancelRemoval">{{ removalError ? '关闭' : '取消' }}</button>
        <button v-if="!removalError" class="remove-confirm" :disabled="orderBusy" @click="removeStock">
          {{ removing ? '正在同步…' : '确认删除' }}
        </button>
      </div>
    </dialog>
  </div>
</template>

<style scoped>
.sectors {
  --limit-yellow: #ffe600;
  --limit-green: #00ce83;
  --dot-edge: #050c18;
  display: grid;
  grid-template-columns: 176px minmax(0, 1fr);
  gap: var(--gap);
  height: max(360px, calc(100dvh - var(--bar) - 2 * var(--gap) - 1px));
  font-size: 13px;
}
.panel, .column { display: flex; flex-direction: column; overflow: hidden; min-height: 0; }
.panel-head { flex-shrink: 0; }
.directory .panel-head { gap: 3px; padding-inline: 6px 4px; white-space: nowrap; }
.total { background: var(--soft); color: var(--accent); margin-right: auto; padding-inline: 3px; font-size: 11px; border-radius: 4px; font-weight: 600; }
.directory .icon-button { flex: none; width: 24px; height: 24px; }
.directory .icon-button:hover:enabled { box-shadow: inset 0 0 0 1px var(--accent); }
.refresh, .lock[aria-pressed="true"] { color: var(--accent); background: var(--soft); }
.refresh[aria-busy="true"] svg { animation: spin .8s linear infinite; }
@keyframes spin { to { transform: rotate(1turn); } }
.search {
  background: var(--subtle);
  display: flex;
  gap: 6px;
  align-items: center;
  height: 26px;
  padding: 0 7px;
  color: var(--muted);
  border: 1px solid var(--line);
  border-radius: 4px;
  flex-shrink: 0;
}
.search input { flex: 1; min-width: 0; border: none; outline: none; background: transparent; font-size: 12px; color: var(--text); }
.search input::placeholder { color: var(--muted); }
.search:focus-within { border-color: var(--accent); }
.directory .search { margin: 3px 5px 4px; }
.sort-note { margin: 0 9px 4px; font-size: 11px; color: var(--muted); }
.list, .rows { flex: 1; overflow-y: auto; scrollbar-width: thin; scrollbar-color: var(--grid) transparent; }
.list { border-top: 1px solid var(--line); padding-block: 2px; background: var(--surface); scroll-padding-top: 28px; }
.board-row {
  position: relative;
  display: flex;
  height: 28px;
  color: var(--body);
  align-items: center;
}
.board-row.pinned + .board-row:not(.pinned) { box-shadow: inset 0 1px var(--grid); }
.board-row.fixed { position: sticky; top: 0; z-index: 2; background: var(--surface); }
.fixed .grip { visibility: hidden; }
.board-entry {
  flex: 1;
  min-width: 0;
  justify-content: start;
  height: 100%;
  gap: 2px;
  padding-left: 4px;
  text-align: left;
  border-radius: 0;
}
.pin { flex: none; width: 20px; height: 23px; color: var(--muted); }
.pin.fixed-pin { display: grid; place-items: center; color: var(--accent); }
button.pin:not([aria-pressed="true"]) svg { transform: rotate(35deg); opacity: .66; }
.pin[aria-pressed="true"], .pin:hover:enabled { color: var(--accent); }
.pin:hover:enabled { background: var(--surface); }
.pin:disabled { cursor: not-allowed; }
.board-name, strong { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.board-name { flex: 0 1 auto; min-width: 0; color: #fff; }
.average {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  flex: none;
  margin-left: auto;
  white-space: nowrap;
  font-size: 12px;
  font-weight: 600;
}
.average:is(.limit-up, .limit-down)::before {
  content: '';
  width: 14px;
  height: 14px;
  outline: 1px solid var(--dot-edge);
  border-radius: 50%;
}
.average.limit-up::before { background: var(--limit-yellow); }
.average.limit-down::before { background: var(--limit-green); }
.average.limit-up.limit-down::before {
  background: linear-gradient(to right,
    var(--limit-yellow) 0 6px, var(--dot-edge) 6px 8px, var(--limit-green) 8px 100%);
}
.grip, .heading svg { flex-shrink: 0; color: var(--muted); }
.grip { width: 4px; height: 12px; background: radial-gradient(circle, currentColor 1px, transparent 1.2px) 0 0 / 4px 4px; }
.list button[draggable="true"] .grip { cursor: grab; }
.list button[draggable="false"] .grip { opacity: .35; }
.board-row.dragging { background-color: var(--soft); color: var(--accent); }
.board-row.before .board-entry::after, .board-row.after .board-entry::after {
  position: absolute;
  content: '';
  inset-inline: 2px;
  height: 3px;
  background: var(--accent);
  pointer-events: none;
}
.board-row.before .board-entry::after { top: 0; }
.board-row.after .board-entry::after { bottom: 0; }
.board-row:hover, .tabs button:hover { background-color: var(--subtle); }
.board-row.selected { color: var(--accent); background-color: var(--soft); font-weight: 600; }
.board-row.selected .board-entry { box-shadow: inset 3px 0 var(--accent); }
.board-row.selected .grip { color: inherit; }
.controls { justify-content: flex-start; gap: 5px 12px; padding: 5px 9px; flex-wrap: wrap; }
.tabs { display: flex; gap: 2px; flex-wrap: wrap; align-items: center; }
.tabs button { gap: 5px; height: 24px; color: var(--body); padding: 0 8px; font-size: 12px; border-radius: 4px; }
.quote-status { color: var(--muted); font-size: 12px; }
.quote-status.cached { color: var(--avg); font-weight: 600; }
.mode { padding: 2px; background: var(--subtle); border-radius: 5px; }
.mode button[aria-pressed="true"] { background: var(--accent); color: light-dark(white, #10192e); font-weight: 600; }
.controls .search { margin-left: auto; width: 180px; }
.grid { display: grid; flex: 1; min-height: 0; border-top: 1px solid var(--line); }
.column + .column { border-left: 1px solid var(--grid); }
.heading {
  flex: none;
  height: v-bind('headingHeight + "px"');
  padding: 0 10px;
  gap: 7px;
  background-color: var(--subtle);
  border-radius: 0;
  border-bottom: 1px solid var(--line);
  justify-content: flex-start;
}
.heading strong { font-size: 13px; font-weight: 650; }
.heading .average { font-size: 13px; }
.heading.expanded strong, .heading.expanded .average { font-size: 15px; }
.current .heading, .heading:hover { background-color: var(--soft); color: var(--accent); }
.current .heading { box-shadow: inset 0 2px var(--accent); }
.heading:hover svg { color: inherit; }
.rows { background: var(--surface); color: #fff; }
ol, .quote-heads {
  display: grid;
  grid-template-columns: repeat(var(--tracks), minmax(0, 1fr));
  list-style: none;
  padding: 0;
  margin: 0;
}
li, .quote-heads > div {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 52px 60px;
  align-items: center;
  gap: 3px;
  height: 30px;
  padding: 0 6px;
  border-bottom: 1px solid var(--line);
  box-shadow: 1px 0 var(--line);
}
.quote-heads {
  position: sticky;
  top: 0;
  z-index: 1;
  font-size: 11px;
  color: var(--muted);
  background: var(--subtle);
}
.quote-heads > div { height: 22px; }
.quote-heads span + span { text-align: right; }
.single li, .single .quote-heads > div {
  grid-template-columns: minmax(0, 1fr) 68px 76px minmax(0, 2.7fr);
  gap: 9px;
  padding-inline: 10px;
}
.single .quote-heads > div { height: v-bind('labelHeight + "px"'); font-size: 13px; }
.single li { height: v-bind('rowHeight + "px"'); font-size: 16px; box-shadow: none; }
.single li:is(.limit-up, .limit-down) { padding-inline: 8px; }
.single .chart-label { text-align: left; padding-left: 6px; }
.single .change { font-size: 15px; }
.change.cache-time { color: var(--muted); font-size: 11px; font-weight: 500; }
.single .cache-time { font-size: 14px; }
.single li:not(.limit-up, .limit-down) { box-shadow: inset -1px 0 var(--grid); }
li.hit, li:hover { background: var(--soft); }
.member-name { display: flex; flex-direction: column; min-width: 0; line-height: 1.1; }
.stock-tag {
  align-self: flex-end;
  max-width: 100%;
  padding-inline: 3px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 10px;
  line-height: 11px;
  color: #a5dfff;
  background: #21415f;
  border-radius: 3px;
}
.single .stock-tag { margin-top: 3px; font-size: 12px; line-height: 17px; padding-inline: 5px; }
li strong { font-weight: 500; }
li:is(.limit-up, .limit-down) { border: 2px solid; padding-inline: 4px; }
li.limit-up { color: var(--up); border-color: #fffa00; }
li.limit-down { color: var(--down); border-color: #d640ff; }
.change { font-size: 12px; font-weight: 600; text-align: right; font-variant-numeric: tabular-nums; }
.empty { display: grid; justify-items: center; gap: 8px; margin: auto; padding: 28px 8px; color: var(--muted); }
.empty button { color: var(--accent); }
.stock-menu, .stock-dialog {
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--grid);
  border-radius: 8px;
  box-shadow: 0 10px 32px #07132840;
}
.stock-menu { position: fixed; inset: auto; margin: 0; padding: 4px; max-width: calc(100vw - 8px); }
.stock-menu button { display: flex; width: 100%; justify-content: flex-start; padding: 8px 18px; border-radius: 4px; }
.stock-menu .remove-item { color: var(--up); }
.stock-menu button:is(:hover, :focus-visible):enabled { background: var(--soft); }
.stock-dialog { width: min(388px, calc(100vw - 24px)); padding: 20px; overflow-wrap: anywhere; }
.stock-dialog::backdrop { background: #050c1880; }
.stock-dialog h2 { font-size: 16px; }
.stock-dialog p { margin-top: 12px; line-height: 1.7; }
.stock-dialog input { width: 100%; margin-top: 12px; padding: 8px; border: 1px solid var(--grid); border-radius: 4px; background: var(--subtle); color: inherit; }
.dialog-note { color: var(--body); }
.dialog-actions { display: flex; justify-content: flex-end; gap: 10px; margin-top: 20px; }
.dialog-actions button { background: var(--subtle); border: 1px solid var(--grid); padding: 6px 14px; border-radius: 5px; }
.dialog-actions .clear-tag { margin-right: auto; }
.dialog-actions .save-tag { background: #215fe1; color: white; border-color: transparent; }
.dialog-actions .remove-confirm { background: #bf3043; border-color: transparent; color: white; }
.dialog-actions button:hover:enabled { filter: brightness(1.12); }
.dialog-actions button:disabled, .stock-menu button:disabled { cursor: not-allowed; opacity: .65; }
[role="alert"] {
  padding: 5px var(--pad);
  font-size: 12px;
  color: light-dark(#92500a, #f1c37e);
  background: color-mix(in srgb, var(--avg) 10%, var(--surface));
}
@media (max-width: 1020px) {
  .quote-status { order: 1; flex-basis: 100%; }
}
@media (max-width: 760px) {
  .sectors { height: auto; grid-template-columns: minmax(0, 1fr); }
  .directory { height: 184px; }
  .detail { height: max(370px, calc(100dvh - var(--bar) - 184px - 3 * var(--gap))); }
  .controls .search { flex: 1 1 145px; }
  .controls { gap: 4px 6px; padding: 5px; }
  .tabs button { padding: 0 5px; }
}
@media (max-width: 480px) {
  .single li, .single .quote-heads > div {
    grid-template-columns: minmax(58px, 1fr) 58px 64px minmax(0, 1.8fr);
    gap: 4px;
    padding-inline: 5px;
  }
  .single li:is(.limit-up, .limit-down) { padding-inline: 3px; }
  .single .quote-heads > div { font-size: 12px; }
  .single li { font-size: 14px; }
  .single .change { font-size: 13px; }
}
</style>
