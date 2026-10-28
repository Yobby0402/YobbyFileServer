import { ArrowUpRight } from 'lucide-react'
import { HistorySample } from '../samples/HistorySample'
import { FeedbackSample } from '../samples/FeedbackSample'
import '../styles/samples.css'

export function SamplesPage() {
  return (
    <>
      <div className="samples-intro"><p className="eyebrow">A LITTLE MOTION. A LOT OF CLARITY.</p><div className="samples-title-row"><h1>交互样例</h1><span className="sample-version">DESIGN PREVIEW / 01</span></div><p>让每一次操作，都有回应。<span>这里的示例内容不会写入你的工作数据。</span></p></div>
      <div className="samples-grid"><HistorySample /><FeedbackSample /></div>
      <div className="samples-bottom-note"><p>短促的动效，清楚的信息，始终可操作的界面。</p><a className="text-link" href="/workbench/">体验工作区入口 <ArrowUpRight size={14} /></a></div>
    </>
  )
}
