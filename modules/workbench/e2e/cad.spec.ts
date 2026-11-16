import { test, expect } from '@playwright/test'
import { login } from './helpers'
import { readFileSync } from 'node:fs'

const editorDouble = readFileSync(new URL('./fixtures/cad-editor-contract.html', import.meta.url), 'utf8')

async function attachEditorContract(page: import('@playwright/test').Page) {
  await page.route('**/static/solidcraft/index.html*', route => route.fulfill({
    status: 200, contentType: 'text/html', body: editorDouble,
  }))
}

test('CAD edit is separate from the existing file preview', async ({ page, request }) => {
  await login(page)
  const library = await (await page.request.get('/api/cad/library')).json()
  const name = `cad-entry-${Date.now()}.sc`
  const saved = await page.request.put(`/api/cad/file?path=${name}`, {
    data: Buffer.from('entry fixture'),
    headers: { 'X-CAD-Library': library.library, 'X-CAD-Version': 'new' },
  })
  expect(saved.status()).toBe(201)
  await page.goto('/file_browser')
  const row = page.locator('.file-item').filter({ has: page.getByText(name, { exact: true }) }).first()
  await expect(row.locator('.preview-trigger')).toHaveAttribute('data-filepath', name)
  const edit = row.getByRole('link', { name: `编辑 ${name}`, exact: true })
  await expect(edit).toHaveAttribute('target', '_blank')
  await expect(edit).toHaveAttribute('href', `/cad/?path=${name}`)
  expect((await request.get('/api/cad/library')).status()).toBe(401)
})

test('missing editor is explicit and does not enable save', async ({ page }) => {
  await login(page)
  await page.route('**/static/solidcraft/index.html*', route => route.fulfill({ status: 404 }))
  await page.goto('/cad/')
  await expect(page.locator('#notice')).toContainText('编辑器尚未接入')
  await expect(page.getByRole('button', { name: '保存', exact: true })).toBeDisabled()
})

test('host contract: manual save, iframe Ctrl+S, reopen and stale-save protection', async ({ page, context }) => {
  await login(page)
  await attachEditorContract(page)
  await page.goto('/cad/')
  const dimension = page.frameLocator('#cad-frame').getByLabel('测试尺寸')
  await dimension.fill('32')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  const name = `cad-save-${Date.now()}.sc`
  await page.getByLabel('文件名', { exact: true }).fill(name)
  await page.getByRole('button', { name: '保存到此目录' }).click()
  await expect(page.locator('#save-state')).toHaveText('已保存')
  const stale = await context.newPage()
  await attachEditorContract(stale)
  await stale.goto(`/cad/?path=${name}`)
  await expect(stale.frameLocator('#cad-frame').getByLabel('测试尺寸')).toHaveValue('32')
  await dimension.fill('40')
  await dimension.press('Control+s')
  await expect(page.locator('#save-state')).toHaveText('已保存')
  await stale.frameLocator('#cad-frame').getByLabel('测试尺寸').fill('99')
  await stale.getByRole('button', { name: '保存', exact: true }).click()
  await expect(stale.locator('#notice')).toContainText('文件已修改')
  expect(await (await page.request.get(`/api/cad/file?path=${name}`)).json()).toEqual({ dimension: '40' })
  await expect(stale.frameLocator('#cad-frame').getByLabel('测试尺寸')).toHaveValue('99')
  await expect(stale.locator('#save-state')).toHaveText('未保存')
  await stale.close({ runBeforeUnload: false })
})

test('host contract: an edit made during saving stays unsaved', async ({ page }) => {
  await login(page)
  await attachEditorContract(page)
  await page.goto('/cad/')
  const dimension = page.frameLocator('#cad-frame').getByLabel('测试尺寸')
  await dimension.fill('20')
  await page.route('**/api/cad/file?*', async route => {
    if (route.request().method() === 'PUT') await dimension.fill('30')
    await route.continue()
  })
  await page.getByRole('button', { name: '保存', exact: true }).click()
  const name = `cad-revision-${Date.now()}.sc`
  await page.getByLabel('文件名', { exact: true }).fill(name)
  await page.getByRole('button', { name: '保存到此目录' }).click()
  await expect(page.locator('#save-state')).toHaveText('未保存')
  expect(await (await page.request.get(`/api/cad/file?path=${name}`)).json()).toEqual({ dimension: '20' })
})

test('host contract: STEP opens as a new design and export produces a download', async ({ page }) => {
  await login(page)
  const name = `cad-import-${Date.now()}.step`
  expect((await page.request.post('/create_file', {
    data: { filename: name, path: '', content: 'STEP source fixture' },
  })).ok()).toBeTruthy()
  await attachEditorContract(page)
  await page.goto(`/cad/?path=${name}`)
  await expect(page.frameLocator('#cad-frame').getByLabel('测试尺寸')).toHaveValue('25')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByLabel('文件名', { exact: true })).toHaveValue(name.replace('.step', '.sc'))
  await page.getByRole('button', { name: '保存到此目录' }).click()
  await expect(page.locator('#save-state')).toHaveText('已保存')
  expect(await (await page.request.get(`/api/cad/file?path=${name}`)).text()).toBe('STEP source fixture')
  const downloaded = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出 STL' }).click()
  expect((await downloaded).suggestedFilename()).toBe(name.replace('.step', '.stl'))
})

test('host contract: a cancelled directory request cannot change the next save dialog', async ({ page }) => {
  await login(page)
  const folder = `cad-directory-${Date.now()}`
  await page.request.post('/create_folder', { data: { foldername: folder, path: '' } })
  await attachEditorContract(page)
  await page.goto('/cad/')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  let release: () => void = () => {}
  const pending = new Promise<void>(resolve => { release = resolve })
  await page.route(`**/api/cad/library?path=${folder}`, async route => {
    await pending
    await route.continue()
  })
  await page.locator('#save-directory').selectOption(folder)
  await page.getByRole('button', { name: '取消', exact: true }).click()
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.locator('#save-directory')).toHaveValue('')
  const response = page.waitForResponse(url => url.url().endsWith(`path=${folder}`))
  release()
  await response
  await expect(page.locator('#directory-path')).toHaveText('/')
})

test('host contract: editing waits until the source file has loaded', async ({ page }) => {
  await login(page)
  const library = await (await page.request.get('/api/cad/library')).json()
  const name = `cad-loading-${Date.now()}.sc`
  await page.request.put(`/api/cad/file?path=${name}`, {
    data: Buffer.from(JSON.stringify({ dimension: '42' })),
    headers: { 'X-CAD-Library': library.library, 'X-CAD-Version': 'new' },
  })
  await attachEditorContract(page)
  let release: () => void = () => {}
  const pending = new Promise<void>(resolve => { release = resolve })
  await page.route(`**/api/cad/file?path=${name}`, async route => {
    await pending
    await route.continue()
  })
  const requested = page.waitForRequest(request => request.url().endsWith(`path=${name}`))
  await page.goto(`/cad/?path=${name}`)
  await requested
  const dimension = page.frameLocator('#cad-frame').getByLabel('测试尺寸')
  await expect(dimension).toBeVisible()
  await expect(page.getByRole('button', { name: '保存', exact: true })).toBeDisabled()
  let editable = true
  try { await dimension.click({ trial: true, timeout: 500 }) } catch { editable = false }
  expect(editable).toBe(false)
  release()
  await expect(page.getByRole('button', { name: '保存', exact: true })).toBeEnabled()
  await expect(dimension).toHaveValue('42')
  await dimension.fill('43')
  await expect(page.locator('#save-state')).toHaveText('未保存')
})
