import { expect, test } from '@playwright/test'
import { login } from './helpers'

test.setTimeout(60000)

test.use({
  launchOptions: { args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] },
  permissions: ['microphone'],
})

test('microphone preparation is distinct from stopping when device access is delayed', async ({ page }) => {
  await page.addInitScript(() => {
    const acquire = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices)
    navigator.mediaDevices.getUserMedia = async constraints => {
      await new Promise(resolve => setTimeout(resolve, 6000))
      return acquire(constraints)
    }
  })
  await login(page, '/voice-notes')
  await page.getByRole('button', { name: '新建笔记', exact: true }).first().click()
  await page.getByRole('button', { name: '开始录音', exact: true }).click()
  await expect(page.getByText('正在准备麦克风', { exact: true })).toBeVisible()
  await expect(page.getByText('正在录音', { exact: true })).toBeVisible({ timeout: 15000 })
  await page.getByRole('button', { name: '停止录音', exact: true }).click()
  await expect(page.locator('audio')).toHaveAttribute('src', /\/audio$/, { timeout: 15000 })
})

test('voice notes login returns to note workspace and persists Markdown', async ({ page }) => {
  await login(page, '/voice-notes')
  await expect(page).toHaveURL(/\/voice-notes/)
  await page.getByRole('button', { name: '新建笔记', exact: true }).first().click()
  await page.getByLabel('笔记标题').fill('公共边界笔记')
  await page.getByLabel('Markdown 笔记').fill('# agenda\n\nKeep this text.')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByText('笔记已保存', { exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByLabel('Markdown 笔记')).toHaveValue('# agenda\n\nKeep this text.')
  const id = new URL(page.url()).searchParams.get('note')
  const note = await page.request.get(`/api/voice-notes/notes/${id}`)
  expect((await note.json()).title).toBe('公共边界笔记')
})

test('a delayed note save protects navigation and retains edits made while saving', async ({ page }) => {
  await login(page, '/voice-notes')
  await page.getByRole('button', { name: '新建笔记', exact: true }).first().click()
  await page.getByLabel('Markdown 笔记').fill('First draft')
  let release!: () => void
  const delayed = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/voice-notes/notes/*', async route => {
    if (route.request().method() === 'PUT') await delayed
    await route.continue()
  })
  await page.getByRole('button', { name: '保存', exact: true }).click()
  try {
    await page.getByLabel('Markdown 笔记').fill('Newer unsaved draft')
    await expect(page.getByRole('button', { name: '新建笔记', exact: true })).toBeDisabled()
  } finally { release() }
  await expect(page.getByText('笔记已保存', { exact: true })).toBeVisible()
  await expect(page.getByLabel('Markdown 笔记')).toHaveValue('Newer unsaved draft')
  await expect(page.getByRole('button', { name: '保存', exact: true })).toBeEnabled()
})

test('recording saves real browser MediaRecorder bytes without requiring a speech model', async ({ page }) => {
  await login(page, '/voice-notes')
  await page.getByRole('button', { name: '新建笔记', exact: true }).first().click()
  await expect(page.getByLabel('实时字幕', { exact: true })).not.toBeChecked()
  await page.getByRole('button', { name: '开始录音', exact: true }).click()
  await expect(page.getByText('正在录音', { exact: true })).toBeVisible({ timeout: 15000 })
  await page.waitForTimeout(11000)
  await page.getByRole('button', { name: '停止录音', exact: true }).click()
  await expect(page.locator('audio')).toHaveAttribute('src', /\/audio$/, { timeout: 15000 })
  const source = await page.locator('audio').getAttribute('src')
  const audio = await page.request.get(source!)
  expect(audio.status()).toBe(200)
  expect((await audio.body()).length).toBeGreaterThan(1000)
  await page.locator('audio').evaluate((element: HTMLAudioElement) => element.load())
  await expect.poll(() => page.locator('audio').evaluate((element: HTMLAudioElement) => element.readyState)).toBeGreaterThan(0)
  expect(await page.locator('audio').evaluate((element: HTMLAudioElement) => element.error)).toBeNull()
  const record = await page.request.get(source!.replace('/audio', ''))
  expect((await record.json()).transcription.state).toBe('idle')
})

test('reload retains unsynced chunks and recovery does not reopen microphone', async ({ page, context }) => {
  await login(page, '/voice-notes')
  await page.getByRole('button', { name: '新建笔记', exact: true }).first().click()
  await context.route('**/api/voice-notes/recordings/*/chunks/*', route => route.abort())
  await page.getByRole('button', { name: '开始录音', exact: true }).click()
  await expect(page.getByText('正在录音', { exact: true })).toBeVisible({ timeout: 15000 })
  await page.waitForTimeout(11000)
  await page.getByRole('button', { name: '停止录音', exact: true }).click()
  await expect(page.getByRole('button', { name: '恢复同步', exact: true })).toBeVisible({ timeout: 15000 })
  page.once('dialog', dialog => dialog.accept())
  await page.reload()
  await expect(page.getByRole('button', { name: '停止录音', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '恢复同步', exact: true })).toBeVisible()
  await context.unroute('**/api/voice-notes/recordings/*/chunks/*')
  await page.getByRole('button', { name: '恢复同步', exact: true }).click()
  await expect(page.locator('audio')).toHaveAttribute('src', /\/audio$/, { timeout: 15000 })
  await expect(page.getByRole('button', { name: '恢复同步', exact: true })).toHaveCount(0)
})

test('five minutes without upload acknowledgement stops recording and keeps pending audio', async ({ page, context }) => {
  await login(page, '/voice-notes')
  await page.getByRole('button', { name: '新建笔记', exact: true }).first().click()
  await context.route('**/api/voice-notes/recordings/*/chunks/*', route => route.abort())
  await page.getByRole('button', { name: '开始录音', exact: true }).click()
  await expect(page.getByText('正在录音', { exact: true })).toBeVisible({ timeout: 15000 })
  await expect(page.getByText(/尚未同步：/)).toBeVisible({ timeout: 15000 })
  await page.clock.setFixedTime(new Date(Date.now() + 301000))
  await expect(page.getByRole('button', { name: '停止录音', exact: true })).toHaveCount(0, { timeout: 5000 })
  await expect(page.getByText(/连续五分钟未能同步/)).toBeVisible()
  await expect(page.getByRole('button', { name: '恢复同步', exact: true })).toBeVisible({ timeout: 10000 })
  page.once('dialog', dialog => dialog.accept())
  await page.close()
})

test('Android sized view has usable tabs without horizontal overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await login(page, '/voice-notes')
  await page.getByRole('button', { name: '新建笔记', exact: true }).first().click()
  await expect(page.getByRole('button', { name: '开始录音', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '会议笔记', exact: true }).click()
  await page.getByLabel('Markdown 笔记').fill('手机端笔记')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByText('笔记已保存', { exact: true })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy()
  await page.screenshot({ path: '../../output/playwright/voice-mobile.png', fullPage: true })
  await page.getByRole('button', { name: '录音', exact: true }).click()
  await page.screenshot({ path: '../../output/playwright/voice-mobile-recorder.png', fullPage: true })
})

test('final transcript is manually appended with editable speaker names', async ({ page }) => {
  await login(page, '/voice-notes')
  await page.getByRole('button', { name: '新建笔记', exact: true }).first().click()
  await page.getByLabel('Markdown 笔记').fill('# existing notes')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByText('笔记已保存', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '开始录音', exact: true }).click()
  await expect(page.getByText('正在录音', { exact: true })).toBeVisible({ timeout: 15000 })
  await page.waitForTimeout(1000)
  await page.getByRole('button', { name: '停止录音', exact: true }).click()
  await expect(page.locator('audio')).toHaveAttribute('src', /\/audio$/)
  await page.getByRole('button', { name: '最终转写', exact: true }).click()
  await expect(page.getByText('转写完成', { exact: true })).toBeVisible({ timeout: 15000 })
  await expect(page.getByLabel('Markdown 笔记')).toHaveValue('# existing notes')
  await page.getByLabel('SPK0 名称').fill('Alice')
  let release!: () => void
  const delayed = new Promise<void>(resolve => { release = resolve })
  await page.route('**/recordings/*/append', async route => { await delayed; await route.continue() })
  await page.getByRole('button', { name: '追加到笔记', exact: true }).click()
  try {
    await expect(page.getByLabel('Markdown 笔记')).toBeDisabled()
    await expect(page.getByLabel('笔记标题')).toBeDisabled()
    await expect(page.getByRole('button', { name: '新建笔记', exact: true })).toBeDisabled()
  } finally { release() }
  await expect(page.getByLabel('Markdown 笔记')).toHaveValue(/# existing notes[\s\S]*Alice[\s\S]*测试转写，保留原文。/)
  await expect(page.getByLabel('Markdown 笔记')).toBeEnabled()
  await page.screenshot({ path: '../../output/playwright/voice-desktop.png', fullPage: true })
})

test('live caption network failure cannot block stopping and saving original audio', async ({ page, context }) => {
  await login(page, '/voice-notes')
  await page.getByRole('button', { name: '新建笔记', exact: true }).first().click()
  await page.getByLabel('实时字幕', { exact: true }).check()
  await context.route('**/captions?offset_ms=*', route => route.abort())
  await page.getByRole('button', { name: '开始录音', exact: true }).click()
  await expect(page.getByText('正在录音', { exact: true })).toBeVisible({ timeout: 15000 })
  await expect(page.locator('.voice-live').getByRole('status')).toContainText(/Failed|Error|失败/, { timeout: 22000 })
  await page.getByRole('button', { name: '停止录音', exact: true }).click()
  await expect(page.locator('audio')).toHaveAttribute('src', /\/audio$/, { timeout: 10000 })
})

test('a transient local acknowledgement abort can retry without losing the stopped recording', async ({ page }) => {
  await page.addInitScript(() => {
    const remove = IDBObjectStore.prototype.delete
    let aborted = false
    IDBObjectStore.prototype.delete = function (key: IDBValidKey | IDBKeyRange) {
      const request = remove.call(this, key)
      if (this.name === 'chunks' && !aborted) {
        aborted = true
        this.transaction.abort()
      }
      return request
    }
  })
  await login(page, '/voice-notes')
  await page.getByRole('button', { name: '新建笔记', exact: true }).first().click()
  await page.getByRole('button', { name: '开始录音', exact: true }).click()
  await expect(page.getByText('正在录音', { exact: true })).toBeVisible({ timeout: 15000 })
  await page.waitForTimeout(1000)
  await page.getByRole('button', { name: '停止录音', exact: true }).click()
  await expect(page.getByText(/尚未同步：/)).toBeVisible()
  await page.getByTitle('重试同步', { exact: true }).click()
  await expect(page.locator('audio')).toHaveAttribute('src', /\/audio$/, { timeout: 12000 })
  await expect(page.getByRole('button', { name: '恢复同步', exact: true })).toHaveCount(0)
})

test('recovery uses the latest final chunk even when the visible recovery list is stale', async ({ page, context }) => {
  test.setTimeout(45000)
  await login(page, '/voice-notes')
  await page.getByRole('button', { name: '新建笔记', exact: true }).first().click()
  await context.route('**/api/voice-notes/recordings/*/chunks/*', route => route.abort())
  await page.getByRole('button', { name: '开始录音', exact: true }).click()
  await expect(page.getByText('正在录音', { exact: true })).toBeVisible({ timeout: 15000 })
  await page.waitForTimeout(16000)
  // Stop list refreshes after the first chunk; stopping produces another real chunk.
  await context.route('**/api/voice-notes/notes', route => route.abort())
  await page.getByRole('button', { name: '停止录音', exact: true }).click()
  await expect(page.getByText('准备就绪', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '恢复同步', exact: true })).toBeVisible()
  await context.unroute('**/api/voice-notes/recordings/*/chunks/*')
  await page.getByRole('button', { name: '恢复同步', exact: true }).click()
  await context.unroute('**/api/voice-notes/notes')
  await expect(page.locator('audio')).toHaveAttribute('src', /\/audio$/, { timeout: 12000 })
  const source = await page.locator('audio').getAttribute('src')
  const response = await page.request.get(source!.replace('/audio', ''))
  const recording = await response.json()
  expect(recording.duration_ms).toBeGreaterThanOrEqual(15000)
  expect(Object.keys(recording.chunks)).toHaveLength(2)
})
