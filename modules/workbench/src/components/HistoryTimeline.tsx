import { useState } from 'react'
import { ArrowRight, MessageSquare, PencilLine, Clock3 } from 'lucide-react'
import type { HistoryEvent } from '../samples/historyData'

const filters = [
  { id: 'all', label: '全部' },
  { id: 'edit', label: '仅修改' },
  { id: 'comment', label: '仅评论' },
] as const

export function HistoryTimeline({ events }: { events: HistoryEvent[] }) {
  const [filter, setFilter] = useState<'all' | 'edit' | 'comment'>('all')
  const sorted = [...events].sort((a, b) => b.time.localeCompare(a.time))
  const visible = sorted.filter(event => filter === 'all' || event.type === filter)

  return (
    <>
      <div className="history-filters" role="group" aria-label="历史筛选">
        {filters.map(({ id, label }) => <button type="button" key={id} aria-pressed={filter === id} onClick={() => setFilter(id)}>{label}<span aria-hidden="true">{events.filter(event => id === 'all' || event.type === id).length}</span></button>)}
      </div>
      <div className="history-scroll" tabIndex={0} aria-label="任务历史记录">
        {events.length === 0 ? <div className="history-empty"><Clock3 size={26} /><strong>还没有历史记录</strong><p>任务的修改与评论会显示在这里。</p></div>
          : visible.length === 0 ? <div className="history-empty"><MessageSquare size={26} /><strong>当前筛选没有匹配记录</strong><p>切换“全部”查看其他事件。</p></div>
            : <ol className="history-list" aria-label="任务事件">
              {visible.map(event => <li className={`history-event event-${event.type}`} key={event.id}>
                <span className="event-node" aria-hidden="true">{event.type === 'comment' ? <MessageSquare size={13} /> : <PencilLine size={13} />}</span>
                <div className="event-meta"><strong>{event.type === 'comment' ? '添加评论' : `修改${event.field}`}</strong><time dateTime={event.time}>{event.time.slice(11, 16)}</time></div>
                {event.type === 'comment' ? <p className="event-comment">{event.content}</p> : <div className="event-change"><span className="old-value">{event.oldValue}</span><ArrowRight size={13} aria-label="改为" /><span className="new-value">{event.newValue}</span></div>}
              </li>)}
            </ol>}
      </div>
    </>
  )
}
