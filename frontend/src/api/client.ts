/** 后端接口的最小封装，统一处理前缀与错误。 */
const BASE = '/api/v1'

export interface StockSummary {
  symbol: string
  name: string
  price: number
  change_pct: number
}

export interface SectorMember {
  symbol: string
  name: string
}

export interface Sector {
  code: string
  name: string
  members: SectorMember[]
}

export interface SectorQuotes {
  quotes: Record<string, number>
  speed_3m: Record<string, number>
  intraday: Record<string, (number | null)[]>
  limits: Record<string, 1 | -1>
  updated_at: string | null
  live: boolean
  next_refresh_in?: number | null
}

export interface HealthInfo {
  status: string
  app: string
  version: string
  provider: string
}

export interface NoteQuestion {
  code: string
  date: string
  stars: number
  content: string
}

export interface NoteStatement {
  id: number
  date: string
  time: string
  content: string
}

export interface ProviderInfo {
  name: string
  label: string
  user_dir: string
  available: boolean
  message: string
  symbol_count: number
}

export interface StorageInfo {
  symbol_root: string
  date_root: string
}

export interface DatasetStatus {
  dataset: string
  description: string
  period: string
  symbols: number
  start_ts: string | null
  end_ts: string | null
  rows: number
  updated_at: string | null
  source_latest: string | null
  pending: boolean
}

export interface IngestLogItem {
  id: number
  dataset: string
  mode: string | null
  status: string
  row_count: number
  started_at: string | null
  finished_at: string | null
  message: string | null
}

export interface DiskUsage {
  total_bytes: number
  total_files: number
  by_symbol_bytes: number
  by_date_bytes: number
  meta_bytes: number
}

export interface DataStatus {
  provider: ProviderInfo
  data_dir: string
  storage: StorageInfo
  symbols_total: number
  range: { start: string | null; end: string | null }
  disk: DiskUsage
  datasets: DatasetStatus[]
  log: IngestLogItem[]
}

export interface SyncItem {
  dataset: string
  status: string
  rows: number
  symbols: string[]
  start_ts: string | null
  end_ts: string | null
  message: string
}

export interface SyncResult {
  started_at: string
  finished_at: string
  items: SyncItem[]
}

export interface JobState {
  name: string | null
  status: 'idle' | 'running' | 'finished' | 'failed' | 'interrupted'
  started_at: string | null
  finished_at: string | null
  exit_code: number | null
  running: boolean
  progress: number
  text: string
  output: string[]
}

export interface TdxCurrent {
  available: boolean
  code: string
  name: string
}

export interface IntradayPoint {
  t: string
  price: number
  avg: number | null
  volume: number
}

export interface IntradayData {
  code: string
  symbol: string
  source: string
  date: string
  prev_close: number | null
  points: IntradayPoint[]
}

export interface TdxMeta {
  code: string
  symbol: string
  name: string
  float_cap: number | null
  free_cap: number | null
  total_cap: number | null
  unit: string
}

export interface BigOrderMark {
  t: string
  time: string
  price: number
  money: number
  lots: number
  side: 'buy' | 'sell'
  nature: string
  volume: string
}

export interface BigOrderData {
  code: string
  name: string
  price: number | null
  profit: string
  profit_value: number | null
  mainbuy: string
  mainsell: string
  istrade: boolean
  marks: BigOrderMark[]
  pricechange: { t: string; pct: number }[]
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!res.ok) {
    const detail = await res.text()
    throw new Error(`请求失败 ${res.status}: ${detail}`)
  }
  return (await res.json()) as T
}

async function sectorSnapshot(res: Response) {
  if (!res.ok) {
    const error = await res.json().catch(() => null)
    throw new Error(error?.detail || '板块请求失败，请检查本地服务。')
  }
  return {
    data: await res.json() as Sector[],
    updated: res.headers.get('X-Sector-Updated'),
    stale: res.headers.get('X-Sector-Stale') === '1',
    unsaved: res.headers.get('X-Sector-Unsaved') === '1',
    pinnedCount: Number(res.headers.get('X-Sector-Pinned-Count') ?? 0),
    locked: res.headers.get('X-Sector-Locked') === '1',
  }
}

export const api = {
  health: () => request<HealthInfo>('/health'),
  listStocks: () => request<StockSummary[]>('/stocks'),
  sectorQuotes: (symbols: string[], signal: AbortSignal, includeSpeed = true, includeIntraday = false) =>
    request<SectorQuotes>('/sectors/quotes', {
      method: 'POST',
      body: JSON.stringify({ symbols, include_speed: includeSpeed, include_intraday: includeIntraday }),
      signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
    }),
  async sectors(force: boolean, signal: AbortSignal) {
    const res = await fetch(BASE + '/sectors' + (force ? '?force=true' : ''), {
      signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
      cache: 'no-store',
    })
    return res.status === 204 ? null : sectorSnapshot(res)
  },
  async orderSectors(codes: string[], pinned: string[], locked: boolean, signal: AbortSignal) {
    const res = await fetch(BASE + '/sectors/order', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ codes, pinned, locked }),
      signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
    })
    return sectorSnapshot(res)
  },

  tdxCurrent: () => request<TdxCurrent>('/tdx/current'),
  tdxIntraday: (code: string) => request<IntradayData>(`/tdx/intraday?code=${encodeURIComponent(code)}`),
  tdxBigOrders: (code: string) => request<BigOrderData>(`/tdx/bigorders?code=${encodeURIComponent(code)}`),
  tdxMeta: (code: string) => request<TdxMeta>(`/tdx/meta?code=${encodeURIComponent(code)}`),

  listQuestions: (stars?: number) =>
    request<NoteQuestion[]>(`/notes/questions${stars ? `?stars=${stars}` : ''}`),
  createQuestion: (body: { content: string; stars: number }) =>
    request<NoteQuestion>('/notes/questions', { method: 'POST', body: JSON.stringify(body) }),

  listStatements: () => request<NoteStatement[]>('/notes/statements'),
  createStatement: (body: { content: string }) =>
    request<NoteStatement>('/notes/statements', { method: 'POST', body: JSON.stringify(body) }),

  dataStatus: () => request<DataStatus>('/data/status'),
  dataLog: (limit = 50) => request<IngestLogItem[]>(`/data/log?limit=${limit}`),
  syncData: (body: {
    timeframes?: string[]
    symbols?: string[]
    intraday_days?: number
    daily_count?: number
  }) => request<SyncResult>('/data/sync', { method: 'POST', body: JSON.stringify(body) }),

  startDownload: () => request<JobState>('/data/download', { method: 'POST' }),
  startVerify: (days = 5) => request<JobState>(`/data/verify?days=${days}`, { method: 'POST' }),
  jobState: () => request<JobState>('/data/job'),
}
