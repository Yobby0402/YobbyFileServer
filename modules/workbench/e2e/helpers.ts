import type { Page } from '@playwright/test'

export async function login(page: Page, path = '/workbench/') {
  await page.goto(path)
  await page.getByLabel('站点密码', { exact: true }).fill('ui1234')
  await page.getByRole('button', { name: '进入工作台', exact: true }).click()
  await page.waitForURL(url => url.pathname !== '/workbench/login')
}
