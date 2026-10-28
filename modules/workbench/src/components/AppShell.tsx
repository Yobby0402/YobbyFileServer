import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowLeft, ArrowUpRight, ChevronRight, CircleHelp, Home, LogOut, Menu, Moon, Palette, Settings2, Sparkles, Sun, X } from 'lucide-react'
import { Brand } from './Brand'
import { AiDrawer } from './AiDrawer'
import { workspaces } from '../workspaces'
import { readPreference, savePreference } from '../preferences'

export function AppShell({ children, isSamples }: { children: ReactNode; isSamples: boolean }) {
  const [collapsed, setCollapsed] = useState(() => readPreference('sidebar-collapsed') === 'true')
  const [mobileOpen, setMobileOpen] = useState(false)
  const [isMobile, setIsMobile] = useState(() => matchMedia('(max-width: 900px)').matches)
  const [theme, setTheme] = useState(document.documentElement.dataset.theme || 'light')
  const aiDrawer = useRef<HTMLDialogElement>(null)
  const navToggle = useRef<HTMLButtonElement>(null)
  const navClose = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const query = matchMedia('(max-width: 900px)')
    const update = () => { setIsMobile(query.matches); setMobileOpen(false) }
    query.addEventListener('change', update)
    return () => query.removeEventListener('change', update)
  }, [])

  useEffect(() => {
    const close = (event: KeyboardEvent) => { if (event.key === 'Escape' && mobileOpen) closeNavigation() }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [mobileOpen])

  useEffect(() => {
    if (mobileOpen) navClose.current?.focus()
  }, [mobileOpen])

  function closeNavigation() {
    setMobileOpen(false)
    requestAnimationFrame(() => navToggle.current?.focus())
  }

  function toggleNavigation() {
    if (isMobile) setMobileOpen(!mobileOpen)
    else {
      setCollapsed(!collapsed)
      savePreference('sidebar-collapsed', String(!collapsed))
    }
  }

  function toggleTheme() {
    const next = theme === 'dark' ? 'light' : 'dark'
    document.documentElement.dataset.theme = next
    savePreference('theme', next)
    setTheme(next)
  }

  return (
    <div className="app-shell" data-collapsed={collapsed} data-mobile-open={mobileOpen}>
      <a className="skip-link" href="#main-content">跳到主要内容</a>
      {mobileOpen && <button className="nav-scrim" aria-label="关闭导航" onClick={closeNavigation} />}
      <aside className="sidebar" id="main-navigation" inert={isMobile && !mobileOpen}>
        <div className="sidebar-brand"><Brand /><button ref={navClose} className="icon-button mobile-close" onClick={closeNavigation} aria-label="关闭导航面板"><X size={19} /></button></div>
        <nav aria-label="主导航">
          <p className="nav-section-label">工作空间</p>
          <a className={`nav-link ${!isSamples ? 'active' : ''}`} href="/workbench/" aria-current={!isSamples ? 'page' : undefined} title="概览"><Home size={19} /><span>概览</span></a>
          {workspaces.map(({ name, href, icon: Icon }) => <a className="nav-link" href={href} key={href} title={`${name}（旧版）`}><Icon size={19} /><span>{name}</span><ArrowUpRight className="nav-external" size={13} /></a>)}
          <p className="nav-section-label nav-section-second">探索</p>
          <a className={`nav-link ${isSamples ? 'active' : ''}`} href="/workbench/samples" aria-current={isSamples ? 'page' : undefined} title="交互样例"><Palette size={19} /><span>交互样例</span><span className="new-label">NEW</span></a>
        </nav>
        <div className="sidebar-bottom">
          <a className="nav-link" href="/set_root" title="网页设置（旧版）"><Settings2 size={19} /><span>网页设置</span><ArrowUpRight className="nav-external" size={13} /></a>
          <a className="nav-link" href="/help" title="使用帮助（旧版）"><CircleHelp size={19} /><span>使用帮助</span><ArrowUpRight className="nav-external" size={13} /></a>
          <a className="legacy-link" href="/" title="返回旧版"><ArrowLeft size={17} /><span>返回旧版</span></a>
          <div className="sidebar-caption"><span className="status-dot" />本地部署 · 新版预览</div>
        </div>
      </aside>
      <div className="app-body" inert={isMobile && mobileOpen}>
        <header className="topbar">
          <button ref={navToggle} className="icon-button" aria-label="切换导航" aria-controls="main-navigation" aria-expanded={isMobile ? mobileOpen : !collapsed} onClick={toggleNavigation}><Menu size={20} /></button>
          <div className="breadcrumb"><span>工作台</span><ChevronRight size={13} /><strong>{isSamples ? '交互样例' : '概览'}</strong></div>
          <div className="topbar-actions">
            <span className="preview-tag">预览版</span>
            <button className="icon-button" aria-label="AI 侧栏" title="AI 交互预览" onClick={() => aiDrawer.current?.showModal()}><Sparkles size={19} /></button>
            <button className="icon-button" aria-label={`切换为${theme === 'dark' ? '浅' : '深'}色主题`} onClick={toggleTheme}>{theme === 'dark' ? <Sun size={19} /> : <Moon size={19} />}</button>
            <span className="topbar-divider" />
            <form action="/workbench/logout" method="post"><button className="icon-button" aria-label="退出站点" title="退出站点"><LogOut size={18} /></button></form>
          </div>
        </header>
        <main id="main-content" className="main-content" tabIndex={-1}>{children}</main>
        <footer className="page-footer"><span>Yobboy File Server</span><span>专注当下，从容工作。</span></footer>
      </div>
      <AiDrawer dialogRef={aiDrawer} />
    </div>
  )
}
