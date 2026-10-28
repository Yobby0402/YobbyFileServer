import { test, expect } from '@playwright/test'
import { login } from './helpers'

test('shared-password login returns to the requested new page and keeps the legacy session', async ({ page }) => {
  await page.goto('/workbench/samples')
  await page.getByLabel('站点密码', { exact: true }).fill('wrong!')
  await page.getByRole('button', { name: '进入工作台', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('密码错误')
  await page.getByLabel('站点密码', { exact: true }).fill('ui1234')
  await page.getByRole('button', { name: '进入工作台', exact: true }).click()
  await expect(page).toHaveURL(/\/workbench\/samples$/)
  await expect(page.getByRole('heading', { name: '交互样例', exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: '交互样例', exact: true })).toBeVisible()
  await page.getByRole('link', { name: '返回旧版', exact: true }).click()
  await expect(page.getByRole('heading', { name: '选择一个工作区' })).toBeVisible()
})

test('AI preview drawer can be opened and dismissed with focus restored', async ({ page }) => {
  await login(page)
  const opener = page.getByRole('button', { name: 'AI 侧栏', exact: true })
  await expect(opener).toBeVisible()
  await opener.click()
  await expect(page.getByRole('dialog', { name: 'AI 助手 · 交互预览' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toBeHidden()
  await expect(opener).toBeFocused()
})

test('new theme and navigation preferences persist without changing the old theme', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'light' })
  await page.setViewportSize({ width: 1440, height: 1000 })
  await login(page)
  await page.getByRole('link', { name: '返回旧版', exact: true }).click()
  await page.getByRole('button', { name: '主题', exact: true }).click()
  await page.getByRole('button', { name: '海洋蓝', exact: true }).click()
  const oldAppearance = await page.locator('body').evaluate(element => {
    const style = getComputedStyle(element)
    return `${style.backgroundColor}|${style.backgroundImage}`
  })
  await page.getByRole('link', { name: '新版预览', exact: true }).click()
  await page.getByRole('button', { name: '切换为深色主题' }).click()
  await page.getByRole('button', { name: '切换导航' }).click()
  await page.reload()
  await expect(page.getByRole('button', { name: '切换为浅色主题' })).toBeVisible()
  await expect(page.getByRole('button', { name: '切换导航' })).toHaveAttribute('aria-expanded', 'false')
  await page.getByRole('link', { name: '返回旧版', exact: true }).click()
  const oldAppearanceAfter = await page.locator('body').evaluate(element => {
    const style = getComputedStyle(element)
    return `${style.backgroundColor}|${style.backgroundImage}`
  })
  expect(oldAppearanceAfter).toBe(oldAppearance)
})

test('logging out from the workbench also ends the legacy site session', async ({ page }) => {
  await login(page)
  await page.getByRole('button', { name: '退出站点' }).click()
  await expect(page).toHaveURL(/\/workbench\/login$/)
  await page.goto('/')
  await expect(page).toHaveURL(/\/login$/)
})
