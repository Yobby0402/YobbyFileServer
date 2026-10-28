import { test, expect } from '@playwright/test'
import { login } from './helpers'

test('history shows full changes and comments, with matching filters', async ({ page }) => {
  await login(page, '/workbench/samples')
  const history = page.getByRole('region', { name: '任务历史', exact: true })
  const events = history.getByRole('list', { name: '任务事件' }).getByRole('listitem')
  await expect(events).toHaveCount(4)
  await expect(events.first()).toContainText('待验收')
  await history.getByRole('button', { name: '仅评论', exact: true }).click()
  await expect(events).toHaveCount(2)
  await expect(history).toContainText('手机上也可以直接打开工作区，不需要等待悬停效果。')
  await history.getByRole('button', { name: '仅修改', exact: true }).click()
  await expect(events).toHaveCount(2)
  await expect(events.first()).toContainText('进行中')
  await expect(events.first()).toContainText('待验收')
  await page.reload()
  await expect(events).toHaveCount(4)
  await expect(history.getByRole('button', { name: '全部', exact: true })).toHaveAttribute('aria-pressed', 'true')
})

test('history distinguishes an empty list, no matching records, and a hundred events', async ({ page }) => {
  await login(page, '/workbench/samples')
  const history = page.getByRole('region', { name: '任务历史', exact: true })
  await history.getByLabel('示例记录').selectOption('hundred')
  await expect(history.getByRole('listitem')).toHaveCount(100)
  await history.getByRole('button', { name: '仅评论', exact: true }).click()
  await expect(history.getByRole('listitem')).toHaveCount(50)
  await history.getByLabel('示例记录').selectOption('comments')
  await history.getByRole('button', { name: '仅修改', exact: true }).click()
  await expect(history).toContainText('当前筛选没有匹配记录')
  await history.getByLabel('示例记录').selectOption('empty')
  await expect(history).toContainText('还没有历史记录')
})
