export type HistoryEvent = {
  id: string
  type: 'edit' | 'comment'
  time: string
  field?: string
  oldValue?: string
  newValue?: string
  content?: string
}

export const sampleHistory: HistoryEvent[] = [
  { id: 'edit-status', type: 'edit', time: '2026-10-28T10:42:00', field: '任务状态', oldValue: '进行中', newValue: '待验收' },
  { id: 'comment-review', type: 'comment', time: '2026-10-28T10:36:00', content: '入口和任务历史已经完成视觉整理。请重点看看深色主题下的文字对比，以及长评论的阅读体验。手机上也可以直接打开工作区，不需要等待悬停效果。' },
  { id: 'edit-priority', type: 'edit', time: '2026-10-28T10:24:00', field: '优先级', oldValue: '普通', newValue: '重要' },
  { id: 'comment-start', type: 'comment', time: '2026-10-28T09:52:00', content: '先把常用操作放在顺手的位置，再为每一次状态变化提供清楚的反馈。' },
]
