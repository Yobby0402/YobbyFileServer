import type { RefObject } from 'react'
import { ArrowUpRight, Sparkles, X } from 'lucide-react'
import { AiSample } from '../samples/AiSample'
import '../styles/drawer.css'

export function AiDrawer({ dialogRef }: { dialogRef: RefObject<HTMLDialogElement | null> }) {
  return (
    <dialog ref={dialogRef} className="ai-drawer" aria-labelledby="ai-drawer-title" onClick={event => { if (event.target === event.currentTarget) event.currentTarget.close() }}>
      <header className="drawer-heading"><Sparkles size={19} /><div><h2 id="ai-drawer-title">AI 助手 · 交互预览</h2><p>示例内容不会写入工作数据。</p></div><button autoFocus className="icon-button" aria-label="关闭 AI 侧栏" onClick={() => dialogRef.current?.close()}><X size={19} /></button></header>
      <div className="drawer-content"><AiSample /></div>
      <footer><a className="text-link" href="/file_browser">在旧版使用 AI <ArrowUpRight size={14} /></a></footer>
    </dialog>
  )
}
