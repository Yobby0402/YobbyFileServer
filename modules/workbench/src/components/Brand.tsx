import { Layers3 } from 'lucide-react'

export function Brand() {
  return (
    <a className="brand" href="/workbench/" aria-label="Yobboy 工作台首页">
      <span className="brand-mark"><Layers3 size={23} strokeWidth={1.8} /></span>
      <span className="brand-copy"><strong>Yobboy</strong><small>你的个人工作台</small></span>
    </a>
  )
}
