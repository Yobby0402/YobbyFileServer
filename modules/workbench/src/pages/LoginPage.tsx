import { useState, type FormEvent } from 'react'
import { ArrowRight, Eye, EyeOff, LockKeyhole, ShieldCheck } from 'lucide-react'
import { Brand } from '../components/Brand'
import '../styles/login.css'

export function LoginPage() {
  const [password, setPassword] = useState('')
  const [visible, setVisible] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const response = await fetch('/login', {
        method: 'POST',
        headers: { Accept: 'application/json', 'Content-Type': 'application/x-www-form-urlencoded' },
        body: new URLSearchParams({ password }),
      })
      const result = await response.json()
      if (response.ok && result.ok) {
        location.assign(`/workbench/login${location.search}`)
      } else {
        setError(result.error || '登录失败，请重试。')
        setBusy(false)
      }
    } catch {
      setError('暂时无法连接服务器，请稍后重试。')
      setBusy(false)
    }
  }

  return (
    <div className="login-layout">
      <section className="login-intro">
        <Brand />
        <div className="login-story"><span className="eyebrow">YOUR PERSONAL WORKSPACE</span><h1>工作有条理，<br />想法有去处。</h1><p>文件、任务、设计与设备。<br />一个熟悉的地方，一种更清晰的工作方式。</p><div className="login-motif" aria-hidden="true"><div className="motif-sheet sheet-back" /><div className="motif-sheet sheet-middle" /><div className="motif-sheet sheet-front"><span /><span /><span /><div /></div></div></div>
        <span className="login-intro-footer">Yobboy File Server · 新版工作台</span>
      </section>
      <main className="login-main">
        <div className="login-form-wrap">
          <span className="login-lock"><LockKeyhole size={25} /></span>
          <p className="eyebrow">欢迎回来</p><h2>进入你的工作台</h2>
          <p className="login-description">使用站点的 6 位共享密码继续。</p>
          <form onSubmit={submit} className="login-form">
            <label htmlFor="site-password">站点密码</label>
            <div className="password-field">
              <LockKeyhole size={17} aria-hidden="true" />
              <input id="site-password" autoComplete="current-password" type={visible ? 'text' : 'password'} required minLength={6} maxLength={6} value={password} onChange={event => setPassword(event.target.value)} placeholder="输入 6 位密码" disabled={busy} aria-describedby={error ? 'login-error' : undefined} aria-invalid={!!error} />
              <button className="icon-button" type="button" aria-label={visible ? '隐藏密码' : '显示密码'} onClick={() => setVisible(!visible)}>{visible ? <EyeOff size={18} /> : <Eye size={18} />}</button>
            </div>
            <div className="login-error-space">{error && <p id="login-error" role="alert">{error}</p>}</div>
            <button className="primary-button login-submit" disabled={busy} type="submit">{busy ? '正在验证…' : '进入工作台'}<ArrowRight size={17} /></button>
          </form>
          <p className="login-security"><ShieldCheck size={15} />沿用现有站点权限与数据</p>
          <a className="text-link login-legacy" href="/login">使用旧版登录 <ArrowRight size={14} /></a>
        </div>
      </main>
    </div>
  )
}
