import { useState } from 'react'
import { GitBranch, Sparkles } from 'lucide-react'
import { AiSample } from './AiSample'
import { GitSample } from './GitSample'

export function FeedbackSample() {
  const [mode, setMode] = useState('ai')
  return (
    <section className="sample-panel feedback-panel" aria-labelledby="feedback-title">
      <div className="panel-heading"><span className="panel-heading-icon"><Sparkles size={19} /></span><div><h2 id="feedback-title">操作反馈</h2><p>看得懂进度，也看得清结果。</p></div><span className="sample-tag">示例</span></div>
      <div className="feedback-mode" role="group" aria-label="反馈类型"><button aria-pressed={mode === 'ai'} onClick={() => setMode('ai')}><Sparkles size={14} />AI 助手</button><button aria-pressed={mode === 'git'} onClick={() => setMode('git')}><GitBranch size={14} />Git 同步</button></div>
      {mode === 'ai' ? <AiSample /> : <GitSample />}
    </section>
  )
}
