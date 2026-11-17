import { api, json, type Recording } from './api'
import { pending, type PendingRecording, type PendingChunk } from './pending'

export type RecorderStatus = {
  active: boolean; busy: boolean; preparing: boolean; elapsedMs: number; savedMs: number; pendingMs: number
  error: string; stopReason: string; wake: string; level: number; lastSaved: string; recovering: boolean
}
const initial: RecorderStatus = {
  active: false, busy: false, preparing: false, elapsedMs: 0, savedMs: 0, pendingMs: 0,
  error: '', stopReason: '', wake: '', level: 0, lastSaved: '', recovering: false,
}

export class VoiceRecorder {
  status = { ...initial }
  private recorder?: MediaRecorder
  private stream?: MediaStream
  private current?: PendingRecording
  private writes: Promise<void> = Promise.resolve()
  private uploading = false
  private timer?: ReturnType<typeof setInterval>
  private started = 0
  private lastChunk = 0
  private offlineSince = 0
  private wakeLock?: WakeLockSentinel
  private context?: AudioContext
  private analyser?: AnalyserNode
  private emergency: PendingChunk[] = []

  constructor(private changed: (state: RecorderStatus) => void, private saved: () => void) {}
  clearError() { this.update({ error: '', stopReason: '' }) }
  private update(values: Partial<RecorderStatus>) {
    Object.assign(this.status, values)
    this.changed({ ...this.status })
  }
  async recover(item: PendingRecording) {
    if (this.status.active || this.status.busy) return
    if (this.current && this.current.id !== item.id) throw new Error('请先完成当前录音的同步')
    if (this.current) {
      this.update({ recovering: true })
      await this.sync()
      return
    }
    this.update({ busy: true })
    try {
      const latest = (await pending.list()).find(value => value.id === item.id)
      if (!latest) throw new Error('本机待同步录音已更新，请刷新列表')
      this.current = { ...latest, stopped: true }
      await pending.save(this.current)
      this.update({ ...initial, recovering: true, pendingMs: latest.pendingMs, error: '录音已中断；恢复同步不会重新打开麦克风' })
    } catch (error) {
      this.update({ busy: false })
      throw error
    }
    await this.sync()
  }
  async start(noteId: string, captions?: (stream: MediaStream, recordingId: string) => void) {
    if (this.status.active || this.status.busy || this.current) return
    this.update({ ...initial, busy: true, preparing: true })
    try {
      if (!isSecureContext || !navigator.mediaDevices?.getUserMedia) {
        throw new Error('麦克风需要受信任的 HTTPS 连接；请先切换 HTTPS 并检查证书')
      }
      if (!window.MediaRecorder) throw new Error('当前浏览器不支持录音，请使用 Android Chrome')
      // Verify durable local storage before requesting the microphone.
      await pending.list()
      this.stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const mime = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4']
        .find(value => MediaRecorder.isTypeSupported(value))
      if (!mime) throw new Error('浏览器没有支持的录音格式')
      this.recorder = new MediaRecorder(this.stream, { mimeType: mime, audioBitsPerSecond: 64000 })
      const record = await api<Recording>('/recordings', json('POST', { note_id: noteId, mime }))
      this.current = { id: record.id, noteId, mime, count: 0, pendingMs: 0, stopped: false, createdAt: new Date().toISOString() }
      await pending.save(this.current)
      this.started = performance.now()
      this.lastChunk = this.started
      this.offlineSince = 0
      this.writes = Promise.resolve()
      this.recorder.ondataavailable = event => {
        if (!event.data.size) return
        const timestamp = performance.now()
        const durationMs = Math.max(0, Math.round(timestamp - this.lastChunk))
        this.lastChunk = timestamp
        this.writes = this.writes.then(async () => {
          if (!this.current) return
          const sequence = this.current.count
          const next = { ...this.current, count: sequence + 1, pendingMs: this.current.pendingMs + durationMs }
          try {
            await pending.add(next, { recording: next.id, sequence, durationMs, data: event.data })
            this.current = next
            this.update({ pendingMs: next.pendingMs })
            void this.sync()
          } catch (error) {
            this.current = next
            this.emergency.push({ recording: next.id, sequence, durationMs, data: event.data })
            this.update({ error: `${String(error)}；最后片段仅在内存，请导出并保留此页` })
            this.stop()
          }
        })
      }
      this.recorder.onstop = () => {
        this.update({ active: false, busy: true })
        this.release()
        this.writes = this.writes.then(async () => {
          if (this.current) {
            this.current.stopped = true
            await pending.save(this.current)
          }
        }).catch(error => this.update({ busy: false, error: String(error) }))
        void this.writes.then(async () => {
          this.update({ busy: false })
          await this.sync()
        }).catch(error => this.update({ busy: false, error: String(error) }))
      }
      this.recorder.onerror = () => { this.update({ stopReason: '浏览器录音出错，已停止；正在保留已收到的分段' }); this.stop() }
      this.recorder.start(10000)
      this.stream.getAudioTracks().forEach(track => {
        track.addEventListener('ended', () => {
          if (this.recorder?.state === 'recording') {
            this.update({ stopReason: '麦克风连接已断开，录音已停止；正在保存已收到的分段' })
            this.stop()
          }
        })
      })
      this.update({ active: true, busy: false, preparing: false })
      await this.acquireWake()
      try {
        this.context = new AudioContext()
        void this.context.resume()
        this.analyser = this.context.createAnalyser()
        this.context.createMediaStreamSource(this.stream).connect(this.analyser)
      } catch { /* Recording does not depend on a level meter. */ }
      this.timer = setInterval(() => this.tick(), 1000)
      if (captions) captions(this.stream, record.id)
    } catch (error) {
      this.release()
      if (this.current?.count === 0 && this.recorder?.state !== 'recording') {
        const id = this.current.id
        this.current = undefined
        await pending.remove(id).catch(() => {})
        void api(`/recordings/${id}`, { method: 'DELETE' }).catch(() => {})
      }
      const message = error instanceof DOMException && error.name === 'NotAllowedError'
        ? '麦克风权限被拒绝，请在浏览器站点权限中允许麦克风后重试' : String(error)
      this.update({ active: false, busy: false, preparing: false, error: message })
    }
  }
  private tick() {
    let level = 0
    if (this.analyser) {
      const samples = new Uint8Array(this.analyser.fftSize)
      this.analyser.getByteTimeDomainData(samples)
      level = Math.min(1, Math.max(...samples.map(value => Math.abs(value - 128))) / 64)
    }
    this.update({ elapsedMs: performance.now() - this.started, level })
    if (this.offlineSince && Date.now() - this.offlineSince >= 300000) {
      this.update({ stopReason: '连续五分钟未能同步，录音已自动停止；待同步分段保留在本机' })
      this.stop()
    } else if (performance.now() - this.lastChunk > 30000) {
      this.update({ stopReason: '浏览器超过三十秒未提供录音分段，已停止；请保持页面在前台' })
      this.stop()
    }
    void this.sync()
  }
  async acquireWake() {
    if (!this.status.active || document.visibilityState !== 'visible') return
    try {
      if (!navigator.wakeLock) throw new Error()
      this.wakeLock = await navigator.wakeLock.request('screen')
      this.update({ wake: '屏幕保持唤醒' })
      this.wakeLock.addEventListener('release', () => this.update({
        wake: this.status.active ? '屏幕唤醒已释放，请保持页面前台' : '前台录音已结束',
      }))
    } catch {
      this.update({ wake: '无法保持屏幕唤醒，请保持页面前台且勿锁屏' })
    }
  }
  stop() {
    if (this.recorder && this.recorder.state !== 'inactive') {
      this.update({ busy: true })
      this.recorder.stop()
    }
  }
  private release() {
    clearInterval(this.timer)
    this.stream?.getTracks().forEach(track => track.stop())
    this.stream = undefined
    void this.context?.close()
    this.context = undefined
    void this.wakeLock?.release()
    this.wakeLock = undefined
  }
  async sync() {
    if (this.uploading || !this.current) return
    this.uploading = true
    try {
      while (this.emergency.length) {
        await pending.add(this.current, this.emergency[0])
        this.emergency.shift()
      }
      for (;;) {
        const chunk = await pending.first(this.current.id)
        if (!chunk) break
        const record = await api<Recording>(`/recordings/${chunk.recording}/chunks/${chunk.sequence}?duration_ms=${chunk.durationMs}`,
          { method: 'PUT', body: chunk.data, headers: { 'Content-Type': 'application/octet-stream' } })
        // Serialize acknowledgement with new local chunks to avoid losing their metadata.
        const acknowledged = this.writes.then(async () => {
          if (!this.current) return
          const next = { ...this.current, pendingMs: Math.max(0, this.current.pendingMs - chunk.durationMs) }
          await pending.ack(next, chunk.sequence)
          this.current = next
          this.update({ savedMs: record.duration_ms, pendingMs: this.current.pendingMs, lastSaved: new Date().toLocaleTimeString() })
        })
        this.writes = acknowledged.catch(() => {})
        await acknowledged
        this.offlineSince = 0
        if (this.status.error.startsWith('尚未同步：')) this.update({ error: '' })
      }
      if (this.current?.stopped && !this.status.active && !this.status.busy) {
        const item = this.current
        const completed = await api<Recording>(`/recordings/${item.id}/finish`, json('POST', { count: item.count }))
        await pending.remove(item.id)
        this.current = undefined
        this.update({ recovering: false, pendingMs: 0, savedMs: completed.duration_ms })
        this.saved()
      }
    } catch (error) {
      this.offlineSince ||= Date.now()
      this.update({ error: `尚未同步：${String(error)}` })
    } finally {
      this.uploading = false
    }
  }
  async exportPending(recording = this.current) {
    const items: unknown[] = []
    if (recording) {
      const item = await pending.first(recording.id)
      // Export all remaining chunks without removing them.
      if (item || this.emergency.length) {
        const connection = await new Promise<IDBDatabase>((resolve, reject) => {
          const request = indexedDB.open('yfs-voice-notes', 1)
          request.onsuccess = () => resolve(request.result)
          request.onerror = () => reject(request.error)
        })
        const chunks = await new Promise<{ sequence: number; durationMs: number; data: Blob }[]>((resolve, reject) => {
          const tx = connection.transaction('chunks')
          const request = tx.objectStore('chunks').getAll(IDBKeyRange.bound([recording.id, 0], [recording.id, Number.MAX_SAFE_INTEGER]))
          request.onsuccess = () => resolve(request.result)
          request.onerror = () => reject(request.error)
        })
        connection.close()
        for (const chunk of [...chunks, ...this.emergency.filter(value => value.recording === recording.id)]) {
          const data = await new Promise<string>(resolve => {
            const reader = new FileReader()
            reader.onload = () => resolve(String(reader.result))
            reader.readAsDataURL(chunk.data)
          })
          items.push({ sequence: chunk.sequence, durationMs: chunk.durationMs, data })
        }
      }
    }
    const blob = new Blob([JSON.stringify({ format: 'yfs-voice-recovery-1', origin: location.origin, recording, chunks: items })], { type: 'application/json' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = `voice-recovery-${recording?.id || 'empty'}.json`
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
  }
}
