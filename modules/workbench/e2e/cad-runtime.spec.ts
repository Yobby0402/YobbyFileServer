import { test, expect, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { login } from './helpers'

// Opt in because this exercises the locally built WASM editor, never the contract double.
test.skip(!process.env.YFS_CAD_REAL, 'Build the pinned SolidCraft runtime and set YFS_CAD_REAL=1')
test.use({ launchOptions: { args: ['--host-resolver-rules=MAP yfs.test 127.0.0.1', '--no-proxy-server'] } })

async function request(page: Page, method: string, params = {}) {
  const frame = page.frames().find(item => item.url().includes('/static/solidcraft/index.html'))!
  return frame.evaluate(async ({ method, params }) => {
    return (window as any).solidcraft.request(method, params)
  }, { method, params })
}

test('real editor saves and reopens a parametric bracket and exports STEP/STL without internet', async ({ page }, testInfo) => {
  test.setTimeout(240_000)
  await login(page)
  await expect(page).toHaveURL('http://127.0.0.1:5179/workbench/')
  await page.route('**/*', route => {
    const url = new URL(route.request().url())
    return url.hostname === '127.0.0.1' ? route.continue() : route.abort()
  })
  await page.goto('/cad/')
  const save = page.getByRole('button', { name: '保存', exact: true })
  await expect(save).toBeEnabled({ timeout: 120_000 })
  const commands = [
    { command: 'parameters.change', params: { name: 'width', expression: '60 mm' } },
    { command: 'parameters.change', params: { name: 'hole_diameter', expression: '8 mm' } },
    { command: 'sketch.create', params: { plane: 'XZ', name: 'Bracket profile' } },
    { command: 'sketch.line', params: { points: [[0, 0], [40, 0], [40, 6], [6, 6], [6, 30], [0, 30]], closed: true } },
    { command: 'sketch.finish', params: {} },
    { command: 'solid.extrude', params: { distance: 'width', direction: 'negative', body_name: 'Bracket' } },
    { command: 'sketch.create', params: { plane: 'XY', name: 'Mounting holes' } },
    { command: 'sketch.circle.center', params: { center: [25, -15], diameter: 'hole_diameter' } },
    { command: 'sketch.circle.center', params: { center: [25, -45], diameter: 'hole_diameter' } },
    { command: 'sketch.finish', params: {} },
    { command: 'solid.extrude', params: { distance: 6, direction: 'negative', operation: 'cut' } },
  ]
  const built = await request(page, 'engine.batch', { commands })
  expect(built.failed).toBeUndefined()
  expect(built.completed).toBe(commands.length)
  const original = await request(page, 'document.inspect', { measure: true, timeline: 'summary' })
  expect(original.bodies).toHaveLength(1)
  expect(original.bodies[0].volume_mm3).toBeCloseTo(22436.81421, 2)
  expect(original.timeline.length).toBeGreaterThan(0)
  await testInfo.attach('bracket-before-save', { body: JSON.stringify(original, null, 2), contentType: 'application/json' })
  await save.click()
  const name = `bracket-${Date.now()}.sc`
  await page.getByLabel('文件名', { exact: true }).fill(name)
  await page.getByRole('button', { name: '保存到此目录' }).click()
  await expect(page.locator('#save-state')).toHaveText('已保存', { timeout: 30_000 })
  const native = await (await page.request.get(`/api/cad/file?path=${name}`)).body()
  expect(native.subarray(0, 2).toString()).toBe('PK')
  await page.goto(`/cad/?path=${name}`)
  await expect(save).toBeEnabled({ timeout: 120_000 })
  const reopened = await request(page, 'document.inspect', { measure: true, timeline: 'summary' })
  await testInfo.attach('bracket-reopened', { body: JSON.stringify(reopened, null, 2), contentType: 'application/json' })
  expect(reopened.timeline).toEqual(original.timeline)
  expect(reopened.params).toEqual(original.params)
  expect(reopened.bodies[0].volume_mm3).toBeCloseTo(22436.81421, 2)
  const changed = await request(page, 'engine.execute', { command: 'parameters.change', params: { name: 'width', expression: '70 mm' } })
  expect(changed).toBeTruthy()
  await request(page, 'engine.execute', { command: 'parameters.change', params: { name: 'hole_diameter', expression: '10 mm' } })
  const modified = await request(page, 'document.inspect', { measure: true })
  expect(modified.bodies[0].volume_mm3).toBeCloseTo(25937.52220, 2)
  await expect(page.locator('#save-state')).toHaveText('未保存')
  await save.click()
  await expect(page.locator('#save-state')).toHaveText('已保存', { timeout: 30_000 })
  await request(page, 'engine.execute', { command: 'view.home', params: {} })
  await request(page, 'engine.execute', { command: 'view.fit', params: {} })
  await page.screenshot({ path: testInfo.outputPath('bracket.png') })
  let step: Buffer = Buffer.alloc(0)
  for (const format of ['STEP', 'STL']) {
    const download = page.waitForEvent('download')
    await page.getByRole('button', { name: `导出 ${format}`, exact: true }).click()
    const file = await download
    expect(file.suggestedFilename()).toBe(name.replace('.sc', `.${format.toLowerCase()}`))
    const bytes = readFileSync((await file.path())!)
    expect(bytes.length).toBeGreaterThan(100)
    if (format === 'STEP') {
      expect(bytes.toString()).toContain('ISO-10303-21;')
      step = bytes
    } else {
      const triangles = bytes.readUInt32LE(80)
      expect(bytes.length).toBe(84 + triangles * 50)
      let volume = 0
      for (let i = 0; i < triangles; i++) {
        const offset = 84 + i * 50 + 12
        const v = Array.from({ length: 9 }, (_, j) => bytes.readFloatLE(offset + j * 4))
        volume += (v[0] * (v[4] * v[8] - v[5] * v[7]) + v[1] * (v[5] * v[6] - v[3] * v[8]) + v[2] * (v[3] * v[7] - v[4] * v[6])) / 6
      }
      expect(Math.abs(Math.abs(volume) - 25937.52220)).toBeLessThan(26)
    }
  }
  const sourceName = name.replace('.sc', '.step')
  const uploaded = await page.request.post('/upload_files', { multipart: {
    path: '', files: { name: sourceName, mimeType: 'application/octet-stream', buffer: step },
  } })
  expect(uploaded.ok()).toBeTruthy()
  await page.goto(`/cad/?path=${sourceName}`)
  await expect(save).toBeEnabled({ timeout: 120_000 })
  const imported = await request(page, 'document.inspect', { measure: true })
  expect(imported.bodies[0].volume_mm3).toBeCloseTo(25937.52220, 2)
  await save.click()
  await page.getByLabel('文件名', { exact: true }).fill(`imported-${name}`)
  await page.getByRole('button', { name: '保存到此目录' }).click()
  await expect(page.locator('#save-state')).toHaveText('已保存', { timeout: 30_000 })
  expect(await (await page.request.get(`/api/cad/file?path=${sourceName}`)).body()).toEqual(step)
})

test.describe('plain HTTP access', () => {
  test('real editor uses WebGL2 when WebGPU is unavailable on a LAN origin', async ({ page }) => {
    test.setTimeout(150_000)
    await login(page, 'http://yfs.test:5179/workbench/')
    await expect(page).toHaveURL('http://yfs.test:5179/workbench/')
    await page.goto('http://yfs.test:5179/cad/')
    expect(await page.evaluate(() => window.isSecureContext)).toBe(false)
    await expect(page.getByRole('button', { name: '保存', exact: true })).toBeEnabled({ timeout: 120_000 })
    await request(page, 'engine.execute', { command: 'solid.box', params: { length: 10, width: 20, height: 30 } })
    const design = await request(page, 'document.inspect', { measure: true })
    expect(design.bodies[0].volume_mm3).toBeCloseTo(6000, 4)
  })
})
