import { useState } from 'react'
import { Check, Circle, RotateCcw } from 'lucide-react'
import { OperationStatus } from '../components/OperationStatus'

const examples = {
  running: { state: 'active', title: '正在同步', description: '正在推送本地提交，请稍候。' },
  success: { state: 'success', title: '同步完成', description: '拉取与推送均已结束，请确认结果。' },
  failed: { state: 'failed', title: '同步失败', description: '示例：远程连接不可用，本地提交已保留。' },
} as const

export function GitSample() {
  const [scenario, setScenario] = useState<keyof typeof examples>('running')
  const [visible, setVisible] = useState(true)
  return (
    <div className="git-sample">
      <div className="sample-controls"><label htmlFor="git-example-state">Git 示例状态</label><select id="git-example-state" value={scenario} onChange={event => { setScenario(event.target.value as keyof typeof examples); setVisible(true) }}><option value="running">正在同步</option><option value="success">同步完成</option><option value="failed">同步失败</option></select></div>
      <div className="git-example-context"><span className="context-dot" /><strong>workspace / design-preview</strong><span>示例仓库</span></div>
      {visible ? <div className="feedback-area">
        <ol className="git-steps" aria-label="同步步骤"><li><Check size={14} /><div><strong>拉取远程变更</strong><span>拉取完成</span></div><span>01</span></li><li>{scenario === 'success' ? <Check size={14} /> : <Circle size={14} />}<div><strong>推送本地提交</strong><span>{scenario === 'running' ? '推送中' : scenario === 'failed' ? '推送失败' : '推送完成'}</span></div><span>02</span></li></ol>
        <OperationStatus {...examples[scenario]} />
        <details className="operation-details"><summary>技术详情</summary><pre>{scenario === 'failed' ? '示例输出\nfatal: unable to access remote repository' : '示例输出\npull: Already up to date.\npush: ' + (scenario === 'success' ? 'Everything up-to-date' : '正在等待远程响应…')}</pre></details>
        {scenario !== 'running' && <div className="feedback-actions"><span>结果会保留，直到你手动关闭。</span><button className="secondary-button" onClick={() => setVisible(false)}>关闭结果</button></div>}
      </div> : <div className="git-result-closed"><Check size={25} /><p>结果面板已关闭</p><button className="secondary-button" onClick={() => setVisible(true)}><RotateCcw size={13} />再次打开结果</button></div>}
      <p className="git-sample-note">这里只切换示例反馈，不执行真实 Git 操作。</p>
    </div>
  )
}
