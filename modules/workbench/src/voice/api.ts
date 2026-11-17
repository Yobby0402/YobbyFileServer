export type Segment = { start_ms: number; end_ms: number; speaker: string; text: string }
export type Recording = {
  id: string; note_id: string; mime: string; extension: string
  state: string; chunks: Record<string, { duration_ms: number; sha256: string }>
  duration_ms: number; bytes: number; created_at: string; updated_at: string
  transcription: { state: string; text?: string; segments?: Segment[]; error?: string; started_at?: string; actual_model?: string }
}
export type Note = { id: string; title: string; revision: number; markdown: string; updated_at: string; recordings: Recording[] }
export type ServiceStatus = {
  free_bytes: number; low_disk: boolean; https_url: string; queue: number
  model: { state: string; message?: string; backend?: string; job?: { stage?: string; processed_ms?: number; total_ms?: number } }
}
export const base = '/api/voice-notes'

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), 20000)
  try {
    const response = await fetch(base + path, { ...init, signal: controller.signal, cache: 'no-store' })
    if (response.status === 401) {
      throw new Error('登录已过期，请保留待同步录音后重新登录')
    }
    const body = await response.json()
    if (!response.ok) throw new Error(body.error || `请求失败 (${response.status})`)
    return body
  } finally {
    clearTimeout(timeout)
  }
}

export const json = (method: string, body: unknown): RequestInit => ({
  method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
})
export function duration(ms: number) {
  const seconds = Math.max(0, Math.floor(ms / 1000))
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map(value => String(value).padStart(2, '0')).join(':')
}
export function size(bytes: number) {
  return bytes < 1024 ** 3 ? `${(bytes / 1024 ** 2).toFixed(1)} MB` : `${(bytes / 1024 ** 3).toFixed(1)} GB`
}
