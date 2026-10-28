import { History } from 'lucide-react'
import { useState } from 'react'
import { HistoryTimeline } from '../components/HistoryTimeline'
import { sampleHistory } from './historyData'

export function HistorySample() {
  const [scenario, setScenario] = useState('standard')
  const events = scenario === 'empty' ? [] : scenario === 'comments'
    ? sampleHistory.filter(event => event.type === 'comment')
    : scenario === 'hundred'
      ? Array.from({ length: 100 }, (_, index) => ({
        ...sampleHistory[index % sampleHistory.length],
        id: `example-${index}`,
        time: new Date(Date.UTC(2026, 9, 28, 10, 42 - index)).toISOString().slice(0, 19),
      }))
      : sampleHistory

  return (
    <section className="sample-panel history-panel" aria-labelledby="history-title">
      <div className="panel-heading"><span className="panel-heading-icon"><History size={19} /></span><div><h2 id="history-title">任务历史</h2><p>每一步变化，都有迹可循。</p></div><span className="sample-tag">示例</span></div>
      <div className="history-context"><span className="context-dot" /><strong>工作台视觉设计</strong><span>10 月 28 日</span></div>
      <div className="sample-controls"><label htmlFor="history-scenario">示例记录</label><select id="history-scenario" value={scenario} onChange={event => setScenario(event.target.value)}><option value="standard">常规 · 4 条</option><option value="hundred">长列表 · 100 条</option><option value="comments">只有评论</option><option value="empty">空记录</option></select></div>
      <HistoryTimeline key={scenario} events={events} />
      <div className="panel-footnote"><span className="status-dot" />按时间倒序 · 修改与评论完整保留</div>
    </section>
  )
}
