/** 后端接口的最小封装，统一处理前缀与错误。 */
const BASE = '/api/v1'

export interface StockSummary {
  symbol: string
  name: string
  price: number
  change_pct: number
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

export const api = {
  health: () => request<HealthInfo>('/health'),
  listStocks: () => request<StockSummary[]>('/stocks'),

  listQuestions: (stars?: number) =>
    request<NoteQuestion[]>(`/notes/questions${stars ? `?stars=${stars}` : ''}`),
  createQuestion: (body: { content: string; stars: number }) =>
    request<NoteQuestion>('/notes/questions', { method: 'POST', body: JSON.stringify(body) }),

  listStatements: () => request<NoteStatement[]>('/notes/statements'),
  createStatement: (body: { content: string }) =>
    request<NoteStatement>('/notes/statements', { method: 'POST', body: JSON.stringify(body) }),
}
