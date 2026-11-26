import { expect, test } from '@playwright/test'
import { login } from './helpers'

// Hold a real server save while the editor sends its last autosave for the previous file.
test('importing a drawing never redirects later edits into the previous file', async ({ page }) => {
  await login(page)
  const oldName = `old-${Date.now()}.drawio`, newName = `import-${Date.now()}.drawio`
  const xml = (label: string) => `<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/><mxCell id="a" parent="1" vertex="1" value="${label}"/></root></mxGraphModel>`
  const library = (await (await page.request.get('/api/cad/library')).json()).library
  expect((await page.request.post('/drawio_save', { data: { filepath: oldName, version: 'new', content: xml('Original'), library } })).ok()).toBeTruthy()
  await page.route(/\/drawio\?/, route => route.fulfill({ contentType: 'text/html', body: `<output></output><script>
    onmessage = e => { const m=JSON.parse(e.data); if(m.action==='load') document.querySelector('output').textContent=m.xml };
    parent.postMessage(JSON.stringify({event:'init'}),location.origin)</script>` }))
  await page.goto('/drawio_main?filepath=' + oldName)
  const editor = page.frameLocator('#drawio-iframe').locator('output')
  await expect(editor).toContainText('Original')
  const emit = (content: string) => editor.evaluate((_el, msg) => new Promise<void>(resolve => {
    const received = (e: MessageEvent) => { if (e.source === window && e.data === msg) { parent.removeEventListener('message', received); resolve() } }
    parent.addEventListener('message', received); parent.postMessage(msg, location.origin)
  }), JSON.stringify({ event: 'autosave', xml: content }))
  let release!: () => void, started!: () => void
  const gate = new Promise<void>(r => { release = r }), waiting = new Promise<void>(r => { started = r })
  await page.route('**/drawio_save', async route => {
    const body = route.request().postDataJSON()
    if (body.filepath === newName && body.version === 'new') { started(); await gate }
    await route.continue()
  })
  await page.locator('#file-input').setInputFiles({ name: newName, mimeType: 'application/xml', buffer: Buffer.from(xml('Imported')) })
  await waiting
  const oldSave = page.waitForResponse(r => r.url().endsWith('/drawio_save') && r.request().postDataJSON().content.includes('Old-last-edit'))
  await emit(xml('Old-last-edit')); release()
  expect((await oldSave).ok()).toBeTruthy()
  await expect(editor).toContainText('Imported')
  const finalSave = page.waitForResponse(r => r.url().endsWith('/drawio_save') && r.request().postDataJSON().content.includes('New-edit'))
  await emit(xml('New-edit'))
  const saved = await finalSave
  expect(saved.request().postDataJSON().filepath).toBe(newName)
  expect(saved.ok()).toBeTruthy()
  expect(await (await page.request.get('/drawio_main?filepath=' + oldName)).text()).toContain('Old-last-edit')
})
