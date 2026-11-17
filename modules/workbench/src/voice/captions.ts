import workletUrl from './capture-worklet.js?url'
import { api, duration } from './api'

type CaptionResponse = { session: { pending_chunks: number }; next_cursor: number; captions: { text?: string; error?: string; start_ms: number }[] }
export class VoiceCaptions {
  private context?: AudioContext
  private timer?: ReturnType<typeof setInterval>
  private id = ''
  private cursor = 0
  private offset = 0
  private sending = false
  private active = false
  private generation = 0
  private texts: string[] = []
  private lastError = ''
  private lastTextAt = ''
  constructor(private changed: (text: string, status: string) => void) {}

  async start(stream: MediaStream, id: string) {
    const generation = ++this.generation
    this.id = id; this.cursor = 0; this.offset = 0; this.texts = []; this.active = true; this.sending = false
    this.lastError = ''; this.lastTextAt = ''
    try {
      this.changed('', '正在准备实时字幕')
      await api(`/recordings/${id}/captions`, { method: 'POST' })
      if (!this.active || generation !== this.generation) return
      const context = new AudioContext()
      this.context = context
      await context.resume()
      await context.audioWorklet.addModule(workletUrl)
      if (!this.active || generation !== this.generation) { void context.close(); return }
      const node = new AudioWorkletNode(context, 'voice-caption')
      context.createMediaStreamSource(stream).connect(node)
      const silent = context.createGain()
      silent.gain.value = 0
      node.connect(silent).connect(context.destination)
      node.port.onmessage = event => {
        if (!this.active || generation !== this.generation) return
        const offset = this.offset
        this.offset += 15000
        if (this.sending || !navigator.onLine) { this.changed(this.texts.join('\n'), '字幕片段已跳过，原录音继续保存'); return }
        this.sending = true
        void api(`/recordings/${id}/captions?offset_ms=${offset}`, {
          method: 'PUT', headers: { 'Content-Type': 'application/octet-stream' }, body: event.data,
        }).catch(err => {
          if (this.active && generation === this.generation) {
            this.lastError = String(err)
            this.changed(this.texts.join('\n'), this.lastError)
          }
        }).finally(() => { if (generation === this.generation) this.sending = false })
      }
      this.changed('', '等待语音，临时字幕未定稿')
      this.timer = setInterval(() => { void this.poll() }, 3000)
    } catch (error) {
      if (generation === this.generation) this.stop(`字幕不可用：${String(error)}；录音保存不受影响`)
    }
  }
  private async poll() {
    const generation = this.generation
    try {
      const result = await api<CaptionResponse>(`/recordings/${this.id}/captions?after=${this.cursor}`)
      if (!this.active || generation !== this.generation) return
      this.cursor = result.next_cursor
      for (const caption of result.captions) {
        if (caption.error) this.lastError = caption.error
        else if (caption.text) {
          this.texts.push(`${duration(caption.start_ms)}  ${caption.text}`)
          this.lastTextAt = new Date().toLocaleTimeString()
          this.lastError = ''
        }
      }
      this.texts = this.texts.slice(-100)
      this.changed(this.texts.join('\n'), `${this.lastError || '临时字幕'} · 待处理 ${result.session.pending_chunks} · 最后文字 ${this.lastTextAt || '尚无'}`)
    } catch (error) { if (this.active && generation === this.generation) this.changed(this.texts.join('\n'), `字幕更新失败：${String(error)}`) }
  }
  stop(message = '实时字幕已停止，临时文字未定稿') {
    if (this.active) this.changed(this.texts.join('\n'), `${message}${this.lastError ? ` · ${this.lastError}` : ''}`)
    this.active = false
    this.generation++
    clearInterval(this.timer)
    void this.context?.close()
    this.context = undefined
    if (this.id) void api(`/recordings/${this.id}/captions`, { method: 'DELETE' }).catch(() => {})
  }
}
