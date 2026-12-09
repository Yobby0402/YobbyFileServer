import { FolderOpen, ListTodo, ChartNoAxesCombined, Boxes, Workflow, Cable } from 'lucide-react'

const legacyCad = { name: '在线 CAD', label: 'CAD', description: '在线编辑入口，设计保存到文件库。', detail: '参数化建模 · STEP · STL', href: '/cad/', icon: Boxes, color: 'green' }

export const workspaces = [
  { name: '文件浏览器', label: 'FILES', description: '让文件井然有序，让协作自然发生。', detail: '浏览 · Git · 分享', href: '/file_browser', icon: FolderOpen, color: 'green' },
  { name: 'ToDo 任务管理', label: 'TASKS', description: '从一个想法，到每一步有迹可循。', detail: '任务 · 会议 · 汇报', href: '/todo/v2', icon: ListTodo, color: 'blue' },
  { name: '产品对比', label: 'COMPARE', description: '梳理参数，在差异中找到答案。', detail: '参数 · 排序 · 雷达图', href: '/product_compare', icon: ChartNoAxesCombined, color: 'violet' },
  { name: '本地离线 ERP', label: 'OPERATIONS', description: '连接物料与生产，掌握业务脉络。', detail: '库存 · BOM · 工单', href: '/erp', icon: Boxes, color: 'amber' },
  { name: 'Draw.io 编辑器', label: 'DESIGN', description: '用一张图，把复杂的事情讲清楚。', detail: '流程图 · 架构图 · AI', href: '/drawio_main', icon: Workflow, color: 'rose' },
  { name: '串口调试助手', label: 'DEVICES', description: '连接设备，让每一次通信清晰可见。', detail: '连接 · 收发 · 诊断', href: '/serial_tool', icon: Cable, color: 'cyan' },
  ...(document.querySelector('meta[name="yfs-standalone-cad"]') ? [] : [legacyCad]),
]
