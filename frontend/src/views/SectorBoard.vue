<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import Icon from '../Icon.vue'
import StockSparkline from './StockSparkline.vue'
import { api, type Sector, type SectorMember } from '../api/client'
import { useSectorQuotes } from './useSectorQuotes'

const boards = shallowRef<Sector[]>([])
const snapshotTime = ref<string | null>(null)
const updated = computed(() => snapshotTime.value
  ? new Date(snapshotTime.value).toLocaleString('zh-CN', { hour12: false }) : '')
const refreshing = ref(false)
const error = ref('')
const unsaved = ref(false)
const ordering = ref(false)
const pinnedCount = ref(0)
const locked = ref(false)
const pinned = computed(() => new Set(boards.value.slice(0, pinnedCount.value).map(b => b.code)))
const orderError = ref('')
const pageVisible = ref(!document.hidden)
let firstVisit = true
let request: AbortController | undefined

function showSnapshot(result: Awaited<ReturnType<typeof api.orderSectors>>) {
  // 仅锁定、解锁或首行置顶时保留数据引用，避免触发重复行情请求。
  if (snapshotTime.value !== result.updated || result.data.length !== boards.value.length
    || result.data.some((board, i) => board.code !== boards.value[i].code)) {
    boards.value = result.data
  }
  snapshotTime.value = result.updated
  pinnedCount.value = result.pinnedCount
  locked.value = result.locked
  unsaved.value = result.unsaved
  orderError.value = ''
}

async function read(force: boolean, signal: AbortSignal) {
  const result = await api.sectors(force, signal)
  if (signal.aborted || !result) return
  showSnapshot(result)
  error.value = result.stale ? '未能从通达信刷新板块。' : ''
}

// 首次显示时优先呈现上次保存的内容。停留在本页时，仅手动刷新才重新读取。
async function sync() {
  if (document.hidden || request) return
  const controller = new AbortController()
  request = controller
  refreshing.value = true
  try {
    if (firstVisit) {
      firstVisit = false
      // 即使本地快照不可用，也尝试从通达信读取。
      await read(false, controller.signal).catch(() => {})
    }
    if (!document.hidden && !controller.signal.aborted) await read(true, controller.signal)
  } catch (e) {
    if (controller.signal.aborted) return
    error.value = e instanceof Error && e.name === 'Error'
      ? e.message : '刷新失败，请检查通达信和本地服务。'
  } finally {
    refreshing.value = false
    request = undefined
  }
}

function visibilityChanged() {
  pageVisible.value = !document.hidden
  if (pageVisible.value) sync()
  else endDrag()
}
onMounted(() => {
  sync()
  document.addEventListener('visibilitychange', visibilityChanged)
})
onUnmounted(() => {
  document.removeEventListener('visibilitychange', visibilityChanged)
  request?.abort()
  endDrag()
})
defineExpose({ sync, updated, refreshing, error, unsaved })

const boardQuery = ref('')
const memberQuery = ref('')
const selected = ref('')
const list = ref<HTMLElement>()
const grid = ref<HTMLElement>()
const orderBusy = computed(() => refreshing.value || ordering.value)
const canOrder = computed(() => !orderBusy.value && !locked.value && !boardQuery.value.trim() && boards.value.length > 1)
const dragging = ref(-1)
const insertion = ref(-1)
let dragY = 0
let scrollFrame = 0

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
  if (!canOrder.value || from === to || to < 0 || to >= boards.value.length) return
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
  if (locked.value || orderBusy.value) return
  const wasPinned = pinned.value.has(board.code)
  const next = boards.value.filter(b => b.code !== board.code)
  const count = pinnedCount.value + (wasPinned ? -1 : 1)
  next.splice(wasPinned ? count : 0, 0, board)
  if (await saveOrder(next, count, false)) {
    await nextTick()
    const index = filtered.value.findIndex(b => b.code === board.code)
    list.value?.children[index]?.scrollIntoView({ block: 'nearest' })
  }
}

function beginDrag(event: DragEvent, index: number) {
  if (!canOrder.value || !event.dataTransfer) return event.preventDefault()
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('application/x-tesla-sector', boards.value[index].code)
  dragging.value = index
}

// 以行中心为分界。拖至可视区域边缘时持续滚动，插入线随之移动。
function updateInsertion() {
  const el = list.value
  if (!el || !el.firstElementChild) return
  const bounds = el.getBoundingClientRect()
  const step = dragY < bounds.top + 28 ? -6 : dragY > bounds.bottom - 28 ? 6 : 0
  const before = el.scrollTop
  el.scrollTop += step
  const row = el.firstElementChild.getBoundingClientRect()
  const slot = Math.max(0, Math.min(boards.value.length, Math.round((dragY - row.top) / row.height)))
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
const active = computed(() => filtered.value.find(b => b.code === selected.value) ?? filtered.value[0])
const single = ref(false)
const detail = ref<HTMLElement>()
const detailWidth = ref(0)
const detailHeight = ref(0)
const capacity = computed(() => Math.max(1, Math.floor(detailWidth.value / (single.value ? 374 : 198))))
const rowHeight = 48
const firstRow = ref(0)
function scrollRows(event: Event) {
  if (single.value) firstRow.value = Math.floor((event.currentTarget as HTMLElement).scrollTop / rowHeight)
}
let observer: ResizeObserver
onMounted(() => {
  observer = new ResizeObserver(([entry]) => {
    detailWidth.value = entry.contentRect.width
    detailHeight.value = entry.contentRect.height
  })
  if (detail.value) observer.observe(detail.value)
})
onUnmounted(() => observer.disconnect())

watch(boardQuery, () => list.value?.scrollTo(0, 0))
watch(() => active.value?.code, code => {
  if (code && !boardQuery.value) selected.value = code
  memberQuery.value = ''
})
watch([memberQuery, single, () => active.value?.code], () => {
  firstRow.value = 0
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

const chartSymbols = computed(() => {
  if (!single.value || !visible.value.length) return []
  // 按可视高度预读上下几行。大板块滚动时无需反复获取全部分钟线。
  const start = Math.max(0, firstRow.value - 3) * capacity.value
  const end = (firstRow.value + Math.ceil(detailHeight.value / rowHeight) + 3) * capacity.value
  return [...new Set(visible.value[0].rows.slice(start, end).map(m => m.symbol))]
})
const { changes, speeds, intraday, limits, quoteStatus, stats } = useSectorQuotes(
  boards, visible, refreshing, pageVisible, error, chartSymbols,
)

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
      + ' · 涨停 ' + stat.up + ' · 跌停 ' + stat.down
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
          title="从通达信刷新全部自定义板块和成员" aria-label="刷新自定义板块和成员" @click="sync()">
          <Icon name="refresh" :size="16" />
        </button>
      </div>
      <label class="search">
        <Icon name="search" :size="15" />
        <input v-model="boardQuery" type="search" placeholder="搜索板块或股票" aria-label="搜索板块或股票" />
      </label>
      <p v-if="boardQuery.trim() && !locked" class="sort-note">清空搜索后可拖动排序</p>
      <div ref="list" class="list sector-quotes" @dragover="dragOver" @drop="drop" @dragleave="clearInsertion">
        <div v-for="(board, i) in filtered" :key="board.code" class="board-row"
          :class="{ selected: board.code === active?.code, pinned: pinned.has(board.code),
            dragging: dragging === i, before: insertion === i, after: insertion === filtered.length && i === filtered.length - 1 }">
          <button class="board-entry" :aria-pressed="board.code === active?.code"
            :draggable="canOrder" @dragstart="beginDrag($event, i)" @dragend="endDrag"
            @keydown.alt.up.prevent="moveBoard(i, i - 1, true)" @keydown.alt.down.prevent="moveBoard(i, i + 1, true)"
            :title="boardTitle(board) + (canOrder ? ' · 拖动或按 Alt + ↑ / ↓ 在组内排序' : '')" @click="selected = board.code">
            <i class="grip" aria-hidden="true"></i>
            <span class="board-name">{{ board.name }}</span>
            <small class="average" :class="[boardTone(board.code), changeTone(stats[board.code]?.average)]">
              {{ formatChange(stats[board.code]?.average) }}
            </small>
          </button>
          <button class="pin" :disabled="locked || orderBusy" :aria-pressed="pinned.has(board.code)"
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

    <section ref="detail" class="panel detail">
      <div v-if="error || unsaved || orderError" role="alert">
        <span v-if="error">{{ error }}{{ updated ? '当前显示 ' + updated + ' 的数据。' : '' }}</span>
        <span v-if="unsaved">板块数据未能保存到本机，请检查磁盘空间和写入权限。</span>
        <span v-if="orderError">{{ orderError }}</span>
      </div>
      <template v-if="active">
        <div class="controls panel-head">
          <div class="mode tabs" role="group" aria-label="展示方式">
            <button :aria-pressed="!single" @click="single = false"><Icon name="overview" :size="14" />多板同屏</button>
            <button :aria-pressed="single" @click="single = true"><Icon name="expand" :size="14" />单板展开</button>
          </div>
          <span v-if="quoteStatus" class="quote-status">{{ quoteStatus }}</span>
          <label class="search">
            <Icon name="search" :size="15" />
            <input v-model="memberQuery" type="search" placeholder="筛选股票名称或代码" aria-label="在显示的板块内搜索股票名称或代码" />
          </label>
        </div>

        <div ref="grid" class="grid sector-quotes" :style="{ gridTemplateColumns: 'repeat(' + visible.length + ', minmax(0, 1fr))' }">
          <section v-for="board in visible" :key="board.code" class="column" :class="{ current: board.code === active.code }">
            <button class="heading" :title="boardTitle(board) + (single ? ' · 返回多板同屏' : ' · 单板展开')"
              @click="toggleView(board.code)">
              <strong class="board-name">{{ board.name }}</strong>
              <small class="average" :class="[boardTone(board.code), changeTone(stats[board.code]?.average)]">
                {{ formatChange(stats[board.code]?.average) }}
              </small>
              <Icon :name="single ? 'shrink' : 'expand'" :size="13" />
            </button>
            <div class="rows" :class="{ single }" :style="{ '--tracks': single ? capacity : 1 }" @scroll.passive="scrollRows">
              <div v-if="board.rows.length" class="quote-heads">
                <div v-for="n in (single ? Math.min(capacity, board.rows.length) : 1)" :key="n">
                  <span>名称</span>
                  <span>涨跌幅</span>
                  <span title="通达信「3分钟涨幅%」。未取得行情或涨速周期不是 3 分钟时显示 —">3分钟涨速</span>
                  <span v-if="single" class="chart-label">分时简图</span>
                </div>
              </div>
              <ol v-if="board.rows.length" :aria-label="board.name + '，按通达信顺序排列'">
                <li v-for="(m, i) in board.rows" :key="i" :title="(m.name || '暂无名称') + ' ' + m.symbol"
                  :class="{ hit: boardQuery.trim() && match(m, boardQuery.trim().toUpperCase()),
                    'limit-up': limits[m.symbol] === 1, 'limit-down': limits[m.symbol] === -1 }">
                  <strong>{{ m.name || '暂无名称' }}</strong>
                  <span class="change" :class="changeTone(changes[m.symbol])">
                    {{ formatChange(changes[m.symbol]) }}
                  </span>
                  <span class="change" :class="changeTone(speeds[m.symbol])">
                    {{ formatChange(speeds[m.symbol]) }}
                  </span>
                  <StockSparkline v-if="single" :prices="intraday[m.symbol]" :tone="changeTone(changes[m.symbol])" />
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
.list { border-top: 1px solid var(--line); padding-block: 2px; background: var(--surface); }
.board-row {
  position: relative;
  display: flex;
  height: 28px;
  color: var(--body);
  align-items: center;
}
.board-row.pinned + .board-row:not(.pinned) { box-shadow: inset 0 1px var(--grid); }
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
.pin:not([aria-pressed="true"]) svg { transform: rotate(35deg); opacity: .66; }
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
.mode { padding: 2px; background: var(--subtle); border-radius: 5px; }
.mode button[aria-pressed="true"] { background: var(--accent); color: light-dark(white, #10192e); font-weight: 600; }
.controls .search { margin-left: auto; width: 180px; }
.grid { display: grid; flex: 1; min-height: 0; border-top: 1px solid var(--line); }
.column + .column { border-left: 1px solid var(--grid); }
.heading {
  flex: none;
  height: 32px;
  padding: 0 10px;
  gap: 7px;
  background-color: var(--subtle);
  border-radius: 0;
  border-bottom: 1px solid var(--line);
  justify-content: flex-start;
}
.heading strong { font-size: 13px; font-weight: 650; }
.heading .average { font-size: 13px; }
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
  grid-template-columns: minmax(0, 1fr) 54px 62px minmax(0, 2.5fr);
  gap: 6px;
}
.single li { height: v-bind('rowHeight + "px"'); box-shadow: none; }
.single .chart-label { text-align: left; padding-left: 6px; }
.single .change { font-size: 13px; }
.single li:not(.limit-up, .limit-down) { box-shadow: inset -1px 0 var(--grid); }
li.hit, li:hover { background: var(--soft); }
li strong { font-weight: 500; }
li:is(.limit-up, .limit-down) { border: 2px solid; padding-inline: 4px; }
li.limit-up { color: var(--up); border-color: #fffa00; }
li.limit-down { color: var(--down); border-color: #d640ff; }
.change { font-size: 12px; font-weight: 600; text-align: right; font-variant-numeric: tabular-nums; }
.empty { display: grid; justify-items: center; gap: 8px; margin: auto; padding: 28px 8px; color: var(--muted); }
.empty button { color: var(--accent); }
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
@media (max-width: 400px) {
  .single li, .single .quote-heads > div {
    grid-template-columns: minmax(52px, 1fr) 52px 58px minmax(0, 1.7fr);
    gap: 3px;
  }
  .single .change { font-size: 12px; }
}
</style>
