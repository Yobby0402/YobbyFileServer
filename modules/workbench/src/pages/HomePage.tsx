import { ArrowRight, ArrowUpRight, Folder, Info, Palette } from 'lucide-react'
import { workspaces } from '../workspaces'

export function HomePage() {
  return (
    <>
      <section className="home-hero">
        <div><p className="eyebrow">WORKSPACE / 工作空间</p><h1>把工作，安排得井然有序。</h1><p className="hero-description">文件与想法各就其位。选择一个工作区，继续你的下一步。</p><a className="primary-button" href="/workbench/samples">探索新版体验 <ArrowRight size={16} /></a></div>
        <div className="hero-art" aria-hidden="true"><div className="hero-grid" /><div className="hero-paper paper-one" /><div className="hero-paper paper-two"><i /><i /><i /></div><div className="hero-folder"><Folder size={115} strokeWidth={0.9} /></div><span className="art-orbit orbit-one" /><span className="art-orbit orbit-two" /></div>
      </section>
      <section aria-labelledby="workspaces-heading">
        <div className="section-heading"><div><h2 id="workspaces-heading">你的工作区 <span>{String(workspaces.length).padStart(2, '0')}</span></h2><p>熟悉的工具，随时开始。</p></div><span className="section-meta">ALL WORKSPACES</span></div>
        <div className="workspace-grid">
          {workspaces.map(({ name, label, description, detail, href, icon: Icon, color }, index) => (
            <a className={`workspace-card tone-${color}`} href={href} key={href}>
              <div className="workspace-card-top"><span className={`workspace-icon ${index === 0 ? 'folder-icon' : ''}`}>{index === 0 && <span className="folder-paper" />}<Icon size={26} strokeWidth={1.6} /></span><span className="workspace-number">0{index + 1}</span></div>
              <h3>{name}</h3><p>{description}</p>
              <div className="workspace-card-bottom"><span>{detail}</span><ArrowUpRight size={17} /></div>
              <span className="workspace-label">{label}</span>
            </a>
          ))}
        </div>
        <p className="migration-note"><Info size={15} />当前为新版预览，工作区暂时打开旧版；已有功能和数据照常使用。</p>
      </section>
      <a className="sample-banner" href="/workbench/samples"><span className="sample-banner-icon"><Palette size={22} /></span><span><strong>让每一次操作，都有回应。</strong><small>体验新的任务历史、操作反馈与轻量动效。</small></span><span className="sample-banner-action">查看交互样例 <ArrowRight size={16} /></span></a>
    </>
  )
}
