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
}
