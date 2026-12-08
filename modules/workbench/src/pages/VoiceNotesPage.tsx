import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Check, Download, FileText, History, LockKeyhole, Mic, Plus, RefreshCw, Save, ShieldCheck, Square, Trash2, X } from 'lucide-react'
import { api, base, duration, json, size, type Note, type ServiceStatus } from '../voice/api'
import { pending, type PendingRecording } from '../voice/pending'
import { VoiceRecorder, type RecorderStatus } from '../voice/recorder'
import { VoiceCaptions } from '../voice/captions'
import '../styles/voice-notes.css'

const stateName: Record<string, string> = {
  idle: '未开始', queued: '排队中', loading: '模型准备中', transcribing: '正在转写',
  completed: '转写完成', failed: '转写失败', saved: '已保存', recording: '未封存', interrupted: '已中断',
}
const empty: RecorderStatus = { active: false, busy: false, preparing: false, elapsedMs: 0, savedMs: 0, pendingMs: 0, error: '', stopReason: '', wake: '', level: 0, lastSaved: '', recovering: false }

export function VoiceNotesPage() {
  const [notes, setNotes] = useState<Note[]>([])
  const [note, setNote] = useState<Note>()
  const [title, setTitle] = useState('')
  const [markdown, setMarkdown] = useState('')
  const [status, setStatus] = useState<ServiceStatus>()
  const [capture, setCapture] = useState(empty)
  const [local, setLocal] = useState<PendingRecording[]>([])
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [saving, setSaving] = useState(false)
  const [appending, setAppending] = useState(false)
  const [loading, setLoading] = useState(true)
  const [history, setHistory] = useState(false)
  const [tab, setTab] = useState('record')
  const [selected, setSelected] = useState('')
  const [speakers, setSpeakers] = useState<Record<string, string>>({})
  const [visibleSegments, setVisibleSegments] = useState(100)
  const [clock, setClock] = useState(Date.now())
  const [liveEnabled, setLiveEnabled] = useState(false)
  const [liveText, setLiveText] = useState('')
  const [liveStatus, setLiveStatus] = useState('实时字幕已关闭')
  const captionController = useRef<VoiceCaptions | null>(null)
  captionController.current ??= new VoiceCaptions((text, state) => { setLiveText(text); setLiveStatus(state) })
  const refreshRef = useRef<() => void>(() => {})
  const controller = useRef<VoiceRecorder | null>(null)
  controller.current ??= new VoiceRecorder(setCapture, () => refreshRef.current())
  const speechUnavailable = status?.model.state === 'unavailable'
  const dirty = !!note && (title !== note.title || markdown !== note.markdown)
  const record = note?.recordings?.find(value => value.id === selected) || note?.recordings?.at(-1)

  async function refresh() {
    const result = await api<{ notes: Note[] }>('/notes')
    setNotes(result.notes)
    setLocal(await pending.list())
    const service = await api<ServiceStatus>('/status')
    setStatus(service)
    if (note) {
      const updated = await api<Note>(`/notes/${note.id}`)
      setNote(current => current?.id === updated.id ? { ...current, recordings: updated.recordings } : current)
    }
  }
  refreshRef.current = () => { void refresh().catch(err => setError(String(err))) }

  async function openNote(id: string) {
    if (capture.active || capture.busy) { setError('请先停止录音并等待分段写入本机'); return }
    if (dirty && !confirm('笔记有未保存修改，放弃修改并切换？')) return
    setLoading(true)
    try {
      const value = await api<Note>(`/notes/${id}`)
      setNote(value); setTitle(value.title); setMarkdown(value.markdown)
      setSelected(''); setSpeakers({}); setHistory(false); setMessage(''); setError('')
      window.history.replaceState(null, '', `/voice-notes?note=${id}`)
    } catch (err) { setError(String(err)) }
    finally { setLoading(false) }
  }
  async function create() {
    if (dirty && !confirm('笔记有未保存修改，放弃修改并新建？')) return
    setLoading(true)
    try {
      const value = await api<Note>('/notes', json('POST', { title: `${new Date().toLocaleDateString('zh-CN')} 语音笔记` }))
      setNote(value); setTitle(value.title); setMarkdown(value.markdown)
      setSelected(''); setSpeakers({}); setHistory(false)
      window.history.replaceState(null, '', `/voice-notes?note=${value.id}`)
      await refresh()
    } catch (err) { setError(String(err)) }
    finally { setLoading(false) }
  }
  useEffect(() => {
    if (!capture.active) captionController.current?.stop()
  }, [capture.active])
  useEffect(() => {
    let live = true
    void api<{ notes: Note[] }>('/notes').then(async result => {
      if (!live) return
      setNotes(result.notes)
      const requested = new URLSearchParams(location.search).get('note')
      const id = requested || result.notes[0]?.id
      if (id) {
        const value = await api<Note>(`/notes/${id}`)
        if (!live) return
        setNote(value); setTitle(value.title); setMarkdown(value.markdown)
      }
      if (live) {
        setLocal(await pending.list())
        setStatus(await api<ServiceStatus>('/status'))
      }
    }).catch(err => { if (live) setError(String(err)) }).finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [])
  useEffect(() => {
    const timer = setInterval(() => {
      setClock(Date.now())
      refreshRef.current()
      if (!capture.active) void controller.current?.sync()
    }, 5000)
    return () => clearInterval(timer)
  }, [capture.active])
  useEffect(() => {
    const before = (event: BeforeUnloadEvent) => {
      if (capture.active || capture.busy || dirty || local.length || capture.pendingMs) { event.preventDefault(); event.returnValue = '' }
    }
    const visibility = () => { if (document.visibilityState === 'visible') void controller.current?.acquireWake() }
    const online = () => { void controller.current?.sync() }
    window.addEventListener('beforeunload', before)
    document.addEventListener('visibilitychange', visibility)
    window.addEventListener('online', online)
    return () => {
      window.removeEventListener('beforeunload', before)
      document.removeEventListener('visibilitychange', visibility)
      window.removeEventListener('online', online)
    }
  }, [capture, dirty, local.length])

  async function save() {
    if (!note) return
    setSaving(true)
    try {
      const value = await api<Note>(`/notes/${note.id}`, json('PUT', { title, markdown, revision: note.revision }))
      setNote(value); setMessage('笔记已保存'); setError('')
    } catch (err) { setError(String(err)) }
    finally { setSaving(false) }
  }
  async function action(operation: () => Promise<unknown>) {
    try { setError(''); await operation(); await refresh() }
    catch (err) { setError(String(err)) }
  }
  async function append() {
    if (!note || !record || saving || appending) return
    if (dirty) { setError('请先保存当前笔记，再追加转写'); return }
    setAppending(true)
    try {
      const names = Object.fromEntries(speakerIds.map((id, index) => [id, speakers[id] || `讲话人 ${index + 1}`]))
      const value = await api<Note>(`/recordings/${record.id}/append`, json('POST', { revision: note.revision, speakers: names }))
      setNote(value); setMarkdown(value.markdown); setTitle(value.title); setMessage('最终转写已追加到笔记')
    } finally { setAppending(false) }
  }
  const httpsUrl = status?.https_url ? new URL(status.https_url) : undefined
  if (httpsUrl && note) httpsUrl.searchParams.set('note', note.id)
  const secure = window.isSecureContext
  const busy = capture.active || capture.busy || capture.recovering || loading || saving || appending
  const transcript = record?.transcription
  const elapsed = transcript?.started_at ? duration(clock - Date.parse(transcript.started_at)) : ''
  const segments = transcript?.segments || []
  const speakerIds = [...new Set(segments.map(value => value.speaker))]

  return (
    <div className="voice-page">
      <header className="voice-header">
        <a href="/" className="voice-back" title="返回工作区" onClick={event => { if ((busy || dirty || local.length) && !confirm('录音或笔记可能尚未同步，确认离开？')) event.preventDefault() }}><ArrowLeft size={18} /><span>YFS</span></a>
        <span className="voice-header-name">语音笔记</span>
        <span className={`voice-security ${secure ? '' : 'warning'}`}>{secure ? <ShieldCheck size={16} /> : <LockKeyhole size={16} />}{secure ? (location.protocol === 'https:' ? 'HTTPS 安全连接' : '本机安全上下文') : '麦克风需要 HTTPS'}</span>
        <button onClick={() => setHistory(true)} title="笔记历史"><History size={18} /><span>笔记历史</span></button>
      </header>
      <main className="voice-main">
        <div className="voice-heading"><div><p className="voice-eyebrow">VOICE NOTES</p><h1>语音笔记</h1><p className="voice-muted">{note ? new Date(note.updated_at).toLocaleDateString('zh-CN') : loading ? '正在载入笔记' : '尚无笔记'}<span> · </span>{status ? `磁盘剩余 ${size(status.free_bytes)}` : '正在连接服务器'}</p></div><button disabled={busy || loading} onClick={() => void create()}><Plus size={17} />新建笔记</button></div>
        {!secure && <div className="voice-alert warning" role="alert"><div><strong>当前连接不能使用麦克风</strong><p>{httpsUrl ? '切换后请确认服务器证书受信任，并允许此站点使用麦克风。' : '请在服务器启用 HTTPS，并使用与证书匹配的地址访问。'}</p></div>{httpsUrl && <a className="voice-primary" href={httpsUrl.href} onClick={event => { if (dirty || local.length || busy) { event.preventDefault(); setError('切换连接前请先保存笔记并完成待同步录音；本机缓冲不能跨 HTTP/HTTPS 自动迁移') } }}>切换 HTTPS</a>}<details><summary>证书或连接有问题</summary><p>连接失败请检查服务器 HTTPS 监听端口和局域网连通性。证书错误请在设备上安装可信证书，并核对访问地址；仅跳过浏览器警告不能保证录音可用。</p></details></div>}
        {status?.low_disk && <div className="voice-alert warning" role="alert">服务器磁盘不足 1 GB，请先腾出空间；上传失败的录音仍待同步。</div>}
        {(error || capture.error || capture.stopReason) && <div className="voice-alert danger" role="alert"><span>{error || [capture.stopReason, capture.error].filter(Boolean).join('；')}</span><a href={`/workbench/login?next=${encodeURIComponent(location.pathname + location.search)}`}>重新登录</a><button title="关闭提示" onClick={() => { setError(''); controller.current?.clearError() }}><X size={16} /></button></div>}
        {message && <p className="voice-message" role="status"><Check size={16} />{message}</p>}
        {!note ? <section className="voice-empty"><Mic size={32} /><h2>{loading ? '正在载入笔记' : '开始一篇语音笔记'}</h2><button disabled={loading} className="voice-primary" onClick={() => void create()}><Plus size={18} />新建笔记</button></section> : <>
          <div className="voice-note-title"><FileText size={20} /><input aria-label="笔记标题" disabled={loading || appending} value={title} maxLength={160} onChange={event => setTitle(event.target.value)} /><span className="voice-muted">{dirty ? '未保存' : '已保存'}</span></div>
          <nav className="voice-tabs" aria-label="笔记视图">{[['record', '录音'], ['transcript', '转写结果'], ['note', '会议笔记']].map(([key, label]) => <button key={key} aria-selected={tab === key} onClick={() => setTab(key)}>{label}</button>)}</nav>
          <section className={`voice-recorder voice-mobile-${tab === 'record' ? 'show' : 'hide'}`} aria-label="录音">
            <div className="voice-timer"><span className={capture.active ? 'voice-recording-label' : 'voice-muted'}>{capture.preparing ? '正在准备麦克风' : capture.active ? '正在录音' : capture.busy ? '正在写入最后分段' : capture.recovering ? '正在恢复同步' : '准备就绪'}</span><strong>{duration(capture.active || capture.elapsedMs ? capture.elapsedMs : capture.savedMs)}</strong><span className="voice-muted">{capture.wake || '前台录音'}</span></div>
            <div className="voice-record-center"><div className="voice-level" aria-label={`麦克风电平 ${Math.round(capture.level * 100)}`}><span style={{ width: `${capture.level * 100}%` }} /></div><div className="voice-record-actions">{capture.active ? <button className="voice-stop" disabled={capture.busy} onClick={() => controller.current?.stop()}><Square size={18} fill="currentColor" />停止录音</button> : <button className="voice-primary" disabled={busy || !secure || local.length > 0} onClick={() => { setError(''); void controller.current?.start(note.id, liveEnabled ? (stream, id) => { void captionController.current?.start(stream, id) } : undefined) }}><Mic size={19} />开始录音</button>}<button title="重试同步" onClick={() => void controller.current?.sync()}><RefreshCw size={17} /></button></div><div className="voice-save-status" role="status"><Check size={15} />服务器已保存 {duration(capture.savedMs)}<span>待同步 {duration(capture.pendingMs)}</span></div><span className="voice-muted">{capture.lastSaved ? `最后确认 ${capture.lastSaved}` : '等待本次录音'}</span></div>
            <div className="voice-model"><span className="voice-muted">目标模型</span><strong>SenseVoiceSmall</strong><span>{speechUnavailable ? (status?.model.message || '语音转写不可用') : status?.model.backend === 'sensevoice' ? '实际模型：SenseVoiceSmall' : status?.model.backend ? `实际模型：${status.model.backend}（不匹配）` : '尚未加载 / 等待任务'}</span><span className="voice-muted">转写队列 {status?.queue ?? 0}</span><label><input type="checkbox" checked={liveEnabled} disabled={busy || speechUnavailable} onChange={event => setLiveEnabled(event.target.checked)} />实时字幕</label></div>
          </section>
          {liveEnabled && <section className={`voice-live voice-mobile-${tab === 'record' ? 'show' : 'hide'}`} aria-label="实时字幕"><div className="voice-section-heading"><h2>实时字幕</h2><span role="status">{liveStatus}</span></div>{liveText && <p>{liveText}</p>}</section>}
          {local.length > 0 && !capture.active && <section className="voice-pending" aria-label="本机待同步录音"><h2>本机录音恢复</h2>{local.map(value => <div key={value.id}><span>{new Date(value.createdAt).toLocaleString('zh-CN')} · 待同步 {duration(value.pendingMs)}{value.stopped ? '' : ' · 可能已中断'}</span><button disabled={capture.active || capture.busy} onClick={() => void controller.current?.recover(value).catch(err => setError(String(err)))}><RefreshCw size={16} />恢复同步</button><button onClick={() => void controller.current?.exportPending(value).catch(err => setError(String(err)))}><Download size={16} />导出待同步分段</button></div>)}<p className="voice-muted">恢复不会重新打开麦克风。导出包只包含尚未确认的分段，需与服务器已保存部分合并。</p></section>}
          <div className="voice-columns">
            <section className={`voice-results voice-mobile-${tab === 'transcript' ? 'show' : 'hide'}`}><div className="voice-section-heading"><h2>最终转写</h2><span>{transcript ? stateName[transcript.state] || transcript.state : '暂无录音'}</span></div>
              {note.recordings.length > 0 && <select aria-label="选择录音" value={record?.id || ''} onChange={event => { setSelected(event.target.value); setSpeakers({}); setVisibleSegments(100) }}>{note.recordings.map(value => <option value={value.id} key={value.id}>{new Date(value.created_at).toLocaleString('zh-CN')} · {stateName[value.state]} · {duration(value.duration_ms)} · {size(value.bytes)}</option>)}</select>}
              {record ? <>
                <div className="voice-audio-actions">{record.state === 'saved' ? <><audio controls preload="none" src={`${base}/recordings/${record.id}/audio`} /><a href={`${base}/recordings/${record.id}/audio`} title="下载原录音"><Download size={18} /></a></> : <button disabled={busy} onClick={() => { if (confirm('确认这条录音已不在其他页面继续录制？将封存服务器已收到的连续分段。')) void action(() => api(`/recordings/${record.id}/finish`, json('POST', { count: Object.keys(record.chunks).length }))) }}>封存已上传录音</button>}<button title="删除这条原录音和转写，不删除笔记文字" disabled={busy || ['queued', 'loading', 'transcribing'].includes(transcript?.state || '')} onClick={() => { if (confirm('删除这条原录音、分段和转写结果？笔记中的文字不会删除。')) void action(() => api(`/recordings/${record.id}`, { method: 'DELETE' })) }}><Trash2 size={17} /></button></div>
                {['queued', 'loading', 'transcribing'].includes(transcript?.state || '') && <p role="status">{stateName[transcript!.state]} · 已等待 {elapsed}{status?.model.job?.processed_ms ? ` · 已处理 ${duration(status.model.job.processed_ms)}` : ''}</p>}
                {transcript?.error && <p role="alert" className="voice-error">{transcript.error}</p>}
                <div className="voice-transcript-actions"><button disabled={speechUnavailable || record.state !== 'saved' || ['queued', 'loading', 'transcribing'].includes(transcript?.state || '')} onClick={() => void action(() => api(`/recordings/${record.id}/transcribe`, { method: 'POST' }))}><Mic size={16} />{transcript?.state === 'failed' ? '重试转写' : '最终转写'}</button><button disabled={transcript?.state !== 'completed' || dirty || saving || appending} onClick={() => void action(append)}><Plus size={16} />{appending ? '追加中' : '追加到笔记'}</button></div>
                {speakerIds.length > 0 && <div className="voice-speakers">{speakerIds.map((id, index) => <label key={id}><span>{`讲话人 ${index + 1}`}</span><input aria-label={`${id} 名称`} value={speakers[id] ?? `讲话人 ${index + 1}`} maxLength={80} onChange={event => setSpeakers(current => ({ ...current, [id]: event.target.value }))} /></label>)}</div>}
                <div className="voice-transcript">{segments.length ? segments.slice(0, visibleSegments).map((value, index) => <article key={index}><div><strong>{speakers[value.speaker] || `讲话人 ${speakerIds.indexOf(value.speaker) + 1}`}</strong><time>{duration(value.start_ms)}</time></div><p>{value.text}</p></article>) : <p className="voice-muted">{transcript?.state === 'completed' ? transcript.text || '没有检测到可识别语音' : '暂无最终转写结果'}</p>}{segments.length > visibleSegments && <button onClick={() => setVisibleSegments(value => value + 100)}>显示更多</button>}</div>
              </> : <p className="voice-muted voice-empty-copy">暂无录音</p>}
            </section>
            <section className={`voice-editor voice-mobile-${tab === 'note' ? 'show' : 'hide'}`}><div className="voice-section-heading"><h2>会议笔记</h2><button disabled={!dirty || saving || loading || appending} onClick={() => void save()} title="保存 Markdown 笔记"><Save size={17} />{saving ? '保存中' : '保存'}</button></div><textarea disabled={loading || appending} aria-label="Markdown 笔记" spellCheck={false} value={markdown} onChange={event => setMarkdown(event.target.value)} /><div className="voice-editor-footer"><span>{dirty ? '有未保存修改' : 'Markdown 已保存'} · {markdown.length} 字符</span><button disabled={busy || loading || note.recordings.length > 0} title="仅删除笔记；需先删除关联录音" onClick={() => { if (confirm('永久删除这篇 Markdown 笔记？')) void action(async () => { await api(`/notes/${note.id}`, { method: 'DELETE' }); setNote(undefined); setTitle(''); setMarkdown(''); window.history.replaceState(null, '', '/voice-notes') }) }}><Trash2 size={16} /></button></div></section>
          </div>
        </>}
      </main>
      {history && <div className="voice-history-backdrop" onClick={() => setHistory(false)}><aside className="voice-history" role="dialog" aria-modal="true" aria-label="笔记历史" onClick={event => event.stopPropagation()}><div className="voice-section-heading"><h2>笔记历史</h2><button onClick={() => setHistory(false)} title="关闭历史"><X size={18} /></button></div>{notes.map(value => <button key={value.id} disabled={busy} onClick={() => void openNote(value.id)}><FileText size={17} /><span><strong>{value.title}</strong><small>{new Date(value.updated_at).toLocaleString('zh-CN')}</small></span></button>)}</aside></div>}
    </div>
  )
}
