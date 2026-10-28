import { Check, CircleAlert, CirclePause, LoaderCircle, Square } from 'lucide-react'

export type OperationState = 'active' | 'waiting' | 'success' | 'failed' | 'stopped'

const icons = { active: LoaderCircle, waiting: CirclePause, success: Check, failed: CircleAlert, stopped: Square }

export function OperationStatus({ state, title, description, progress }: {
  state: OperationState
  title: string
  description: string
  progress?: number
}) {
  const Icon = icons[state]
  return (
    <div className="operation-status" data-state={state}>
      <div className="operation-status-line" role="status"><span className="operation-status-icon"><Icon size={17} /></span><div><strong>{title}</strong><p>{description}</p></div></div>
      {progress !== undefined && <div className="phase-progress"><div><span>模型加载 · 示例阶段</span><strong>{progress}%</strong></div><progress value={progress} max={100} aria-label="模型加载进度" /></div>}
    </div>
  )
}
