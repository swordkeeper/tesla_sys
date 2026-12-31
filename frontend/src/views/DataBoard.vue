<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api, type DataStatus, type DatasetStatus, type JobState } from '../api/client'

const status = ref<DataStatus | null>(null)
const probed = ref(false)
const loading = ref(false)
const syncing = ref(false)
const syncingTarget = ref('')
const error = ref('')

const job = ref<JobState | null>(null)
const starting = ref(false)
let pollTimer: number | undefined
let active = true

const symbolInput = ref('')
const intradayDays = ref(3)
const dailyCount = ref(250)
const lastSyncRows = ref(0)

const provider = computed(() => status.value?.provider ?? null)
const pendingCount = computed(() => status.value?.datasets.filter((d) => d.pending).length ?? 0)
const symbolsTotal = computed(() => status.value?.symbols_total ?? 0)
const disk = computed(() => status.value?.disk ?? null)

const rangeText = computed(() => {
  const start = status.value?.range?.start
  const end = status.value?.range?.end
  if (!start && !end) return '暂无数据'
  return `${(start || '—').slice(0, 10)} → ${(end || '—').slice(0, 10)}`
})

// 校验按钮：必须等下载任务成功完成才可点，校验完自动置灰，等下一次下载
const canVerify = computed(
  () => !starting.value && !syncing.value && job.value?.name === 'download' && job.value?.status === 'finished'
)

async function load(probe = false) {
  if (!active || loading.value || (probe && document.hidden)) return
  loading.value = true
  error.value = ''
  try {
    status.value = await api.dataStatus(probe)
    probed.value = probe
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  // 默认仅读取本地库，手动刷新状态时才检查通达信。
  load()
  refreshJob()
})

onUnmounted(() => {
  active = false
  if (pollTimer !== undefined) window.clearInterval(pollTimer)
})

async function refreshJob() {
  try {
    job.value = await api.jobState()
  } catch {
    return
  }
  if (job.value?.running) startPolling()
}

function startPolling() {
  if (!active || pollTimer !== undefined) return
  pollTimer = window.setInterval(async () => {
    try {
      job.value = await api.jobState()
    } catch {
      return
    }
    if (!job.value?.running) {
      window.clearInterval(pollTimer)
      pollTimer = undefined
      await load()
      if (job.value?.status === 'finished') ElMessage.success('任务完成')
      if (job.value?.status === 'failed') ElMessage.error('任务失败，请看下方输出')
    }
  }, 2000)
}

async function startJob(kind: 'download' | 'verify') {
  if (starting.value || syncing.value) return
  starting.value = true
  try {
    job.value = kind === 'download' ? await api.startDownload() : await api.startVerify(5)
    startPolling()
    ElMessage.success(kind === 'download' ? '已开始下载行情' : '已开始校验行情')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '任务启动失败')
  } finally {
    starting.value = false
  }
}

const jobLabel = computed(() => {
  const item = job.value
  if (!item?.name) return '暂无任务'
  const name = item.name === 'download' ? '下载行情' : '校验行情'
  const state =
    item.status === 'running'
      ? '运行中'
      : item.status === 'finished'
        ? '已完成'
        : item.status === 'failed'
          ? '失败'
          : item.status === 'interrupted'
            ? '被中断'
            : '空闲'
  return `${name} · ${state}`
})

function fmtTs(value: string | null | undefined) {
  if (!value) return '—'
  return value.length > 16 ? value.slice(0, 16) : value
}

function fmtRange(start: string | null, end: string | null) {
  if (!start && !end) return '暂无数据'
  const short = (v: string | null) => (v ? (v.includes(' ') ? v.slice(0, 10) : v.slice(0, 16)) : '—')
  return `${short(start)} → ${short(end)}`
}

function fmtRows(rows: number) {
  return rows.toLocaleString('zh-CN')
}

function fmtBytes(bytes: number | undefined | null) {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit += 1
  }
  return `${value.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`
}

async function runSync(datasets?: string[]) {
  if (syncing.value) return
  if (probed.value && !provider.value?.available) {
    ElMessage.error('通达信 TQ 不可用，请先启动通达信客户端')
    return
  }
  syncing.value = true
  syncingTarget.value = datasets?.length === 1 ? datasets[0] : ''
  error.value = ''
  try {
    const symbols = symbolInput.value
      .split(/[,，\s]+/)
      .map((s) => s.trim())
      .filter(Boolean)
    const result = await api.syncData({
      timeframes: datasets,
      symbols: symbols.length ? symbols : undefined,
      intraday_days: intradayDays.value,
      daily_count: dailyCount.value,
    })
    lastSyncRows.value = result.items.reduce((sum, i) => sum + i.rows, 0)
    const failed = result.items.filter((i) => i.status === 'failed')
    if (failed.length) {
      ElMessage.warning(`${result.items.length - failed.length} 个数据集成功，${failed.length} 个失败`)
    } else {
      ElMessage.success(`同步完成，写入 ${fmtRows(lastSyncRows.value)} 行`)
    }
    await load()
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
    ElMessage.error('同步失败，请查看页面错误信息')
  } finally {
    syncing.value = false
    syncingTarget.value = ''
  }
}

function pendingText(item: DatasetStatus) {
  if (item.pending) return '有更新'
  if (!item.symbols) return '未入库'
  if (!item.source_latest) return '未检测'
  return '已是最新'
}
</script>

<template>
  <section class="board">
    <div class="board-head">
      <div>
        <h2>数据维护</h2>
        <p class="sub">
          以下数字全部取自本地数据库真实文件<span class="sep">·</span>数据源 通达信 TQ
          <span class="sep">·</span>双份冗余存储
        </p>
      </div>

      <div class="totals">
        <span class="total"><b>{{ symbolsTotal }}</b>只股票已入库</span>
        <span v-if="probed && provider?.available" class="total"><b>{{ pendingCount }}</b>个数据集待更新</span>
      </div>
    </div>

    <div v-if="error" class="error-banner">
      <strong>接口异常</strong>
      <span>{{ error }}</span>
    </div>

    <div class="panel stats-panel">
      <div class="stat">
        <span class="stat-label">已入库股票</span>
        <b class="stat-value">{{ symbolsTotal }}</b>
        <span class="stat-note">只（去重，含各周期）</span>
      </div>
      <div class="stat">
        <span class="stat-label">数据总跨度</span>
        <b class="stat-value">{{ rangeText }}</b>
        <span class="stat-note">库里最早的日 → 最新的日</span>
      </div>
      <div class="stat">
        <span class="stat-label">数据库占用</span>
        <b class="stat-value">{{ fmtBytes(disk?.total_bytes) }}</b>
        <span class="stat-note">{{ fmtRows(disk?.total_files ?? 0) }} 个文件（含两份冗余）</span>
      </div>
      <div class="stat">
        <span class="stat-label">双份冗余</span>
        <b class="stat-value small">{{ fmtBytes(disk?.by_symbol_bytes) }} / {{ fmtBytes(disk?.by_date_bytes) }}</b>
        <span class="stat-note">按股票代码 / 按日期</span>
      </div>
      <div class="stat">
        <span class="stat-label">数据源</span>
        <b class="stat-value small">
          <i class="dot" :class="!probed ? '' : provider?.available ? 'ok' : 'bad'"></i>
          {{ !probed ? '未检测' : provider?.available ? provider.label : '不可用' }}
        </b>
        <span class="stat-note mono ellipsis" :title="status?.data_dir">{{ status?.data_dir || '—' }}</span>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head">
        <div class="panel-title">同步设置</div>
        <div class="panel-meta">留空股票代码则沿用库内已有证券</div>
      </div>

      <div class="controls">
        <label class="field grow">
          <span>股票代码</span>
          <input v-model="symbolInput" class="input" placeholder="600519.SH, 000001.SZ（逗号或空格分隔）" />
        </label>

        <label class="field">
          <span>分时回补天数</span>
          <input v-model.number="intradayDays" class="input short" type="number" min="1" max="30" />
        </label>

        <label class="field">
          <span>日线首次根数</span>
          <input v-model.number="dailyCount" class="input short" type="number" min="20" max="3000" />
        </label>

        <div class="actions">
          <button class="btn" :disabled="syncing || loading" @click="runSync()">
            {{ syncing && !syncingTarget ? '同步中…' : '同步全部' }}
          </button>
          <button
            class="btn alt"
            :disabled="syncing || starting || job?.running || (probed && !provider?.available)"
            :title="probed && !provider?.available ? '通达信 TQ 不可用' : '下载历史与最新行情（后台运行）'"
            @click="startJob('download')"
          >
            {{ job?.running && job?.name === 'download' ? '下载中…' : '下载行情' }}
          </button>
          <button
            class="btn alt"
            :disabled="!canVerify"
            :title="canVerify ? '校验刚下载的数据是否正确，并把数据确认为已入库' : '请先完成「下载行情」，完成后即可校验'"
            @click="startJob('verify')"
          >
            {{ job?.running && job?.name === 'verify' ? '校验中…' : '校验行情' }}
          </button>
          <button class="btn ghost" :disabled="syncing || loading" title="检查通达信 TQ 及各周期最新行情" @click="load(true)">
            {{ loading ? '刷新中…' : '刷新状态' }}
          </button>
        </div>
      </div>
    </div>

    <div v-if="job?.name" class="panel">
      <div class="panel-head">
        <div class="panel-title">任务进度</div>
        <div class="panel-meta">{{ jobLabel }} · 开始 {{ fmtTs(job.started_at) }}</div>
      </div>

      <div class="progress-wrap">
        <div class="progress">
          <i class="progress-fill" :style="{ width: (job.progress ?? 0) + '%' }"></i>
        </div>
        <div class="progress-text">
          <span>{{ job.text || (job.running ? '准备中…' : '—') }}</span>
          <b class="mono">{{ job.progress ?? 0 }}%</b>
        </div>
      </div>

      <pre class="job-log">{{ (job.output ?? []).join('\n') || '等待输出…' }}</pre>
    </div>

    <div class="panel">
      <div class="panel-head">
        <div class="panel-title">库内数据范围</div>
        <div class="panel-meta">大部分股票覆盖的区间（近似）</div>
      </div>

      <div class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>数据集</th>
              <th class="num">股票数</th>
              <th>数据范围</th>
              <th class="num">行数</th>
              <th>状态</th>
              <th class="right">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in status?.datasets ?? []" :key="item.dataset">
              <td>
                <div class="ds-name">{{ item.description }}</div>
                <div class="ds-code mono">{{ item.dataset }} · {{ item.period }}</div>
              </td>
              <td class="num mono">{{ item.symbols }}</td>
              <td class="mono">{{ fmtRange(item.start_ts, item.end_ts) }}</td>
              <td class="num mono">{{ fmtRows(item.rows) }}</td>
              <td>
                <span class="badge" :class="item.pending ? 'warn' : item.symbols && item.source_latest ? 'ok' : 'idle'">
                  {{ pendingText(item) }}
                </span>
              </td>
              <td class="right">
                <button class="mini" :disabled="syncing" @click="runSync([item.dataset])">
                  {{ syncing && syncingTarget === item.dataset ? '同步中…' : '同步' }}
                </button>
              </td>
            </tr>

            <tr v-if="!status?.datasets.length">
              <td colspan="6" class="empty">暂无数据集信息</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="grid">
      <div class="panel">
        <div class="panel-head">
          <div class="panel-title">入库日志</div>
          <div class="panel-meta">最近 12 条</div>
        </div>

        <div class="log-list">
          <div v-for="row in status?.log ?? []" :key="row.id" class="log-item">
            <span class="log-ds mono">{{ row.dataset }}</span>
            <span class="badge" :class="row.status === 'success' ? 'ok' : row.status === 'failed' ? 'bad' : 'idle'">
              {{ row.status }}
            </span>
            <span class="log-text">{{ row.message || '—' }}</span>
            <span class="log-range mono">{{ fmtTs(row.finished_at || row.started_at) }}</span>
          </div>

          <div v-if="!status?.log.length" class="empty">暂无入库记录</div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.board {
  display: flex;
  flex-direction: column;
  gap: 18px;
  animation: rise 0.5s ease both;
}

.board-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 18px;
  flex-wrap: wrap;
}

h2 {
  margin: 0;
  font-size: 27px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--text);
}

.sub {
  margin: 7px 0 0;
  font-size: 13px;
  color: var(--text-3);
}

.sub .sep {
  margin: 0 8px;
  opacity: 0.7;
}

.totals {
  display: flex;
  gap: 10px;
}

.total {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  padding: 8px 14px;
  border: 1px solid var(--border);
  border-radius: 11px;
  background: rgba(255, 255, 255, 0.9);
  font-size: 12px;
  color: var(--text-3);
}

.total b {
  font-size: 18px;
  font-variant-numeric: tabular-nums;
  color: var(--text);
}

.error-banner {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 18px;
  border: 1px solid rgba(212, 83, 94, 0.3);
  border-radius: 13px;
  background: rgba(212, 83, 94, 0.1);
  color: #c04450;
  font-size: 13px;
}

.panel {
  overflow: hidden;
  border: 1px solid rgba(56, 150, 110, 0.18);
  border-radius: var(--radius);
  background: linear-gradient(165deg, #ecf9f2 0%, #e2f4e9 100%);
  box-shadow: var(--shadow);
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 15px 20px;
  border-bottom: 1px solid rgba(56, 150, 110, 0.16);
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.68), rgba(224, 243, 232, 0.55));
}

.panel-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}

.panel-meta {
  font-size: 12px;
  color: var(--text-3);
  font-variant-numeric: tabular-nums;
}

/* 总览卡片 */
.stats-panel {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 1px;
  padding: 0;
  background: rgba(56, 150, 110, 0.16);
}

.stat {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 16px 20px;
  min-width: 0;
  background: linear-gradient(165deg, #ecf9f2 0%, #e2f4e9 100%);
}

.stat-label {
  font-size: 12px;
  letter-spacing: 0.08em;
  color: #4f7a6b;
}

.stat-value {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 22px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--text);
}

.stat-value.small {
  font-size: 15px;
  font-weight: 600;
}

.stat-note {
  font-size: 12px;
  color: var(--text-3);
}

.stat-note.ellipsis {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 任务进度条 */
.progress-wrap {
  padding: 14px 20px 4px;
}

.progress {
  height: 8px;
  border-radius: 999px;
  overflow: hidden;
  background: rgba(56, 150, 110, 0.16);
}

.progress-fill {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, #46ca8b, #2fae74);
  transition: width 0.4s ease;
}

.progress-text {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-top: 8px;
  font-size: 12px;
  color: var(--text-3);
}

/* 数据源状态 */
.source-panel {
  padding: 16px 20px;
}

.source-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 16px;
}

.source-item {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.source-label {
  font-size: 12px;
  letter-spacing: 0.08em;
  color: #4f7a6b;
}

.source-value {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--text);
}

.ellipsis {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
  font-weight: 500;
}

.source-note {
  font-size: 12px;
  color: var(--text-3);
}

.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--text-3);
}

.dot.ok {
  background: var(--down);
}

.dot.bad {
  background: var(--up);
}

/* 同步设置 */
.controls {
  display: flex;
  align-items: flex-end;
  gap: 14px;
  flex-wrap: wrap;
  padding: 16px 20px 18px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
  color: var(--text-3);
}

.field.grow {
  flex: 1 1 280px;
  min-width: 240px;
}

.input {
  height: 38px;
  padding: 0 13px;
  border: 1px solid var(--border);
  border-radius: 11px;
  outline: none;
  background: rgba(255, 255, 255, 0.96);
  color: var(--text);
  font-family: inherit;
  font-size: 13.5px;
  transition: border-color 0.2s, box-shadow 0.2s;
}

.input.short {
  width: 110px;
}

.input:focus {
  border-color: rgba(56, 191, 124, 0.55);
  box-shadow: 0 0 0 3px rgba(56, 191, 124, 0.18);
}

.actions {
  display: flex;
  gap: 10px;
  margin-left: auto;
}

.btn {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 38px;
  padding: 0 20px;
  border: 1px solid rgba(30, 150, 100, 0.3);
  border-radius: 11px;
  background: linear-gradient(135deg, #46ca8b, #2fae74);
  color: #f6fffb;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  box-shadow: 0 12px 24px -16px rgba(24, 120, 80, 0.3);
  transition: transform 0.2s, opacity 0.2s, box-shadow 0.2s;
}

.btn.ghost {
  background: rgba(255, 255, 255, 0.9);
  border-color: var(--border-strong);
  color: var(--text-2);
  box-shadow: none;
}

.btn.alt {
  background: rgba(255, 255, 255, 0.95);
  border-color: rgba(42, 143, 216, 0.35);
  color: #1f6fae;
  box-shadow: none;
}

/* 任务输出 */
.job-log {
  margin: 0;
  padding: 14px 20px 18px;
  max-height: 260px;
  overflow: auto;
  font-family: 'JetBrains Mono', 'Cascadia Mono', Consolas, monospace;
  font-size: 12px;
  line-height: 1.7;
  color: #38564f;
  white-space: pre-wrap;
  word-break: break-all;
  background: rgba(255, 255, 255, 0.55);
}

.btn:hover:not(:disabled) {
  transform: translateY(-1px);
}

.btn:disabled {
  opacity: 0.65;
  cursor: not-allowed;
}

/* 表格 */
.table-wrap {
  overflow-x: auto;
}

.table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.table th,
.table td {
  padding: 12px 14px;
  text-align: left;
  white-space: nowrap;
  border-bottom: 1px solid rgba(56, 150, 110, 0.12);
}

.table th {
  font-size: 12px;
  font-weight: 600;
  color: #4f7a6b;
  background: rgba(255, 255, 255, 0.45);
}

.table tbody tr:hover {
  background: rgba(255, 255, 255, 0.55);
}

.table .num {
  text-align: right;
}

.table .right {
  text-align: right;
}

.ds-name {
  font-weight: 600;
  color: var(--text);
}

.ds-code {
  margin-top: 3px;
  font-size: 11.5px;
  color: var(--text-3);
}

.mono {
  font-family: ui-monospace, 'Cascadia Mono', monospace;
  font-variant-numeric: tabular-nums;
  color: var(--text-2);
}

.badge {
  display: inline-block;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11.5px;
  line-height: 1.5;
}

.badge.ok {
  background: var(--down-soft);
  color: var(--down);
}

.badge.warn {
  background: rgba(239, 176, 60, 0.16);
  color: #a9780f;
}

.badge.bad {
  background: var(--up-soft);
  color: var(--up);
}

.badge.idle {
  background: rgba(38, 78, 96, 0.08);
  color: var(--text-3);
}

.mini {
  height: 28px;
  padding: 0 12px;
  border: 1px solid rgba(30, 150, 100, 0.3);
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.92);
  color: #2a9668;
  font-size: 12px;
  cursor: pointer;
  transition: background 0.18s, color 0.18s;
}

.mini:hover:not(:disabled) {
  background: linear-gradient(135deg, #46ca8b, #2fae74);
  color: #f6fffb;
}

.mini:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

/* 日志 */
.grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  align-items: start;
}

.log-list {
  display: flex;
  flex-direction: column;
  padding: 6px 20px 14px;
}

.log-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 0;
  border-bottom: 1px dashed rgba(56, 150, 110, 0.16);
  font-size: 12.5px;
}

.log-item:last-child {
  border-bottom: none;
}

.log-ds {
  min-width: 84px;
  color: var(--text);
}

.log-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-3);
}

.log-range {
  color: var(--text-3);
  font-size: 11.5px;
}

.empty {
  padding: 22px 0;
  text-align: center;
  font-size: 12.5px;
  color: var(--text-3);
}

@media (max-width: 1180px) {
  .grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
