import { useId, useState } from 'react'
import { ArrowUp, RotateCcw, Sparkles, Square } from 'lucide-react'
import { OperationStatus, type OperationState } from '../components/OperationStatus'

const examples: Record<string, { state: OperationState; title: string; description: string; progress?: number }> = {
  loading: { state: 'active', title: '模型加载', description: '正在载入模型权重。', progress: 64 },
  generating: { state: 'active', title: '生成中', description: '回答正在生成，完成时间尚不确定。' },
  pending: { state: 'waiting', title: '等待确认', description: '先查看变更预览，再决定是否应用。' },
  failed: { state: 'failed', title: '生成失败', description: '示例：模型连接中断。已输出的内容仍保留。' },
  stopped: { state: 'stopped', title: '已停止', description: '已保留输出，可以继续下一次提问。' },
  success: { state: 'success', title: '回答完成', description: '本次回答已经生成完毕。' },
}

export function AiSample() {
  const [scenario, setScenario] = useState('generating')
  const [prompt, setPrompt] = useState('帮我整理今天的工作。')
  const selectId = useId()
  const inputId = useId()
  const feedback = examples[scenario]
  return (
    <div className="ai-sample">
      <div className="sample-controls"><label htmlFor={selectId}>AI 示例状态</label><select id={selectId} value={scenario} onChange={event => setScenario(event.target.value)}><option value="loading">模型加载</option><option value="generating">生成中</option><option value="pending">等待确认</option><option value="failed">生成失败</option><option value="stopped">已停止</option><option value="success">回答完成</option></select></div>
      <div className="sample-chat">
        <div className="sample-user-message"><span>你 · 示例提问</span><p>帮我整理今天的工作。</p></div>
        <div className="sample-assistant-message"><span><Sparkles size={13} />Yobboy AI</span><p>我会先整理文件，再梳理任务，把需要跟进的事项放到一起。<br />你可以从工作区入口继续，按自己的节奏逐步完成。</p></div>
      </div>
      <div className="feedback-area"><OperationStatus {...feedback} />
        {scenario === 'pending' && <details className="operation-details"><summary>查看变更预览</summary><p>示例：将「工作台视觉设计」调整为待验收。本页不应用任何业务变更。</p></details>}
        <div className="feedback-actions">{feedback.state === 'active'
          ? <button className="secondary-button" onClick={() => setScenario('stopped')}><Square size={12} />停止示例</button>
          : <button className="secondary-button" onClick={() => setScenario('generating')}><RotateCcw size={13} />重播示例</button>}<span>仅演示状态，不调用模型</span></div>
      </div>
      <form className="sample-prompt" onSubmit={event => { event.preventDefault(); setScenario('generating') }}>
        <label className="sr-only" htmlFor={inputId}>示例提问</label><textarea id={inputId} rows={2} value={prompt} onChange={event => setPrompt(event.target.value)} placeholder="写下你的想法…" />
        <div><span><Sparkles size={12} />输入聚焦效果</span><button type="submit" className="prompt-button" aria-label="预览生成状态"><ArrowUp size={17} /></button></div>
      </form>
    </div>
  )
}
