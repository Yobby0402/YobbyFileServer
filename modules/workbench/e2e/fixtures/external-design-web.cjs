// Called only by the disposable native-Codex smoke test. No mocked editor or captured file bytes.
const { chromium, expect } = require('@playwright/test')
const fs = require('node:fs')
const [base, stage, fixture] = process.argv.slice(2)
const { commands, xml } = JSON.parse(fs.readFileSync(fixture, 'utf8'))

;(async () => {
  const browser = await chromium.launch({ channel: 'chromium' })
  try {
    const page = await browser.newPage({ baseURL: base })
    await page.route('**/*', route => new URL(route.request().url()).origin === base ? route.continue() : route.abort())
    await page.goto('/workbench/')
    await page.getByLabel('站点密码', { exact: true }).fill('ui1234')
    await page.getByRole('button', { name: '进入工作台', exact: true }).click()
    await page.waitForURL(url => url.pathname === '/workbench/')
    const save = page.getByRole('button', { name: '保存', exact: true })
    async function openCad(path = '') {
      await page.goto('/cad/' + (path ? '?path=' + path : ''))
      await expect(save).toBeEnabled({ timeout: 120000 })
    }
    const engine = (method, params) => page.frames().find(f => f.url().includes('/static/solidcraft/index.html'))
      .evaluate(([method, params]) => window.solidcraft.request(method, params), [method, params])
    async function checkCad(diameter) {
      const model = await engine('document.inspect', { measure: true })
      expect(model.params.find(p => p.name === 'hole_diameter').value).toBeCloseTo(diameter)
      expect(model.bodies[0].volume_mm3).toBeCloseTo((1200 - Math.PI * diameter ** 2 / 4) * 6, 2)
    }
    async function drawing(name, oldLabel, newLabel, create = false) {
      await page.goto('/drawio_main?filepath=' + name)
      const frame = page.frameLocator('#drawio-iframe')
      await frame.locator('.geDiagramContainer').waitFor({ timeout: 60000 })
      if (create) await page.evaluate(xml => document.querySelector('#drawio-iframe').contentWindow.postMessage(
        JSON.stringify({ action: 'load', xml, autosave: 1 }), location.origin), xml)
      const cell = frame.locator('.geDiagramContainer').getByText(oldLabel, { exact: true }).first()
      await expect(cell).toBeVisible({ timeout: 30000 })
      if (!newLabel) return
      await cell.dblclick()
      await page.keyboard.press('Control+a')
      await page.keyboard.insertText(newLabel)
      const saved = page.waitForResponse(r => r.url().endsWith('/drawio_save') && r.ok(), { timeout: 30000 })
      await page.keyboard.press('F2') // mxCellEditor commits the label on F2
      await page.keyboard.press('Control+s')
      await saved
      await expect(frame.locator('.geDiagramContainer').getByText(newLabel, { exact: true }).first()).toBeVisible()
    }
    if (stage === 'edit') {
      await openCad('ai.sc'); await checkCad(10)
      await engine('engine.execute', { command: 'parameters.change', params: { name: 'hole_diameter', expression: '12 mm' } })
      await save.click(); await expect(page.locator('#save-state')).toHaveText('已保存')
      await openCad(); await engine('engine.batch', { commands }); await save.click()
      await page.getByLabel('文件名', { exact: true }).fill('web.sc')
      await page.getByRole('button', { name: '保存到此目录' }).click()
      await expect(page.locator('#save-state')).toHaveText('已保存', { timeout: 30000 })
      await drawing('ai.drawio', 'Revise', 'Browser edit')
      await drawing('web.drawio', 'Review', 'Web original', true)
    } else {
      await openCad('web.sc'); await checkCad(14)
      await drawing('web.drawio', 'AI return')
    }
  } finally { await browser.close() }
})().catch(e => { console.error(e); process.exitCode = 1 })
