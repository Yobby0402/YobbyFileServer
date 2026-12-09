import { test, expect } from '@playwright/test';
import { readFile } from 'node:fs/promises';

const yfs = process.env.HUB_TEST_YFS;
const craft = process.env.HUB_TEST_CRAFT;
const password = process.env.HUB_TEST_PASSWORD;
const phase = process.env.HUB_TEST_PHASE;
const adminPassword = process.env.HUB_TEST_YFS_ADMIN_PASSWORD;
const settings = `${yfs}/server-settings`;
const management = `${settings}/craft`;
const isolated = process.env.HUB_TEST_ISOLATED === '1' && [yfs, craft].every(origin =>
  origin && ['localhost', '127.0.0.1', '[::1]'].includes(new URL(origin).hostname));

test.use({ ignoreHTTPSErrors: true, channel: 'chromium' });
test.skip(!isolated || !password, 'Requires HUB_TEST_ISOLATED=1, loopback HTTPS addresses, and test credentials');

async function openFiles(page) {
  await page.getByRole('link', { name: '打开 文件浏览器' }).click();
  await expect(page).toHaveURL(`${yfs}/login?next=/file_browser`);
  await page.locator('#lockPassword').pressSequentially(password);
  await expect(page).toHaveURL(`${yfs}/file_browser`);
}

function fixturePdf() {
  const stream = 'BT /F1 18 Tf 28 220 Td (Hub smoke test) Tj ET';
  const objects = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 480 280] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>', `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`];
  let pdf = '%PDF-1.4\n';
  const offsets = objects.map((value, index) => {
    const offset = pdf.length;
    pdf += `${index + 1} 0 obj\n${value}\nendobj\n`;
    return `${String(offset).padStart(10, '0')} 00000 n \n`;
  });
  return [...Buffer.from(`${pdf}xref\n0 6\n0000000000 65535 f \n${offsets.join('')}trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${pdf.length}\n%%EOF\n`)];
}

for (const [index, origin] of [yfs, craft].entries()) {
  test(`home ${index + 1} preserves file access with the complete Craft backend stopped`, async ({ page }, info) => {
    test.skip(phase !== 'offline', 'Run this with the isolated Craft service stopped');
    const mutations = [];
    page.on('request', request => {
      if (!['GET', 'HEAD'].includes(request.method())) mutations.push(request.url());
    });
    await page.goto(`${origin}/`);
    await expect(page).toHaveTitle('Craft Hub');
    await expect(page.getByRole('heading', { name: 'SolidCraft', exact: true })).toHaveCount(1);
    await expect(page.locator('[data-group="Craft"] [data-unavailable]:visible')).toHaveCount(17);
    await expect(page.locator('[data-group="Craft"] [data-open][href]')).toHaveCount(0);
    await expect(page.getByRole('link', { name: 'Craft 管理与更新' })).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('offline-hub.png') });
    const details = page.getByRole('button', { name: 'PhotoCraft 详情' });
    const icon = page.locator('[data-id="photocraft"] img');
    await expect(icon).toBeVisible();
    await expect.poll(() => icon.evaluate(image => image.complete && image.naturalWidth > 0)).toBe(true);
    await details.press('Enter');
    const dialog = page.getByRole('dialog', { name: 'PhotoCraft' });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole('heading', { name: 'Non-destructive editing' })).toBeVisible();
    await expect(dialog.getByRole('link', { name: '打开 PhotoCraft' })).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('offline-details.png') });
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(details).toBeFocused();
    await page.getByRole('button', { name: '列表' }).click();
    await expect(page.getByRole('button', { name: '列表' })).toHaveAttribute('aria-pressed', 'true');
    await page.getByLabel('排序').selectOption('name');
    await expect(page.locator('#apps > li').first()).not.toHaveAttribute('data-id', 'files');
    const search = page.getByRole('searchbox');
    await search.fill('文件浏览器');
    await expect(page.getByRole('heading', { name: 'PhotoCraft' })).toHaveCount(0);
    await expect(page.getByRole('heading', { name: '文件浏览器' })).toBeVisible();
    expect(mutations).toEqual([]);
    await openFiles(page);
    await expect(page.getByText('probe.txt', { exact: true })).toBeVisible();
  });
}

test('opens the standalone SolidCraft editor after Craft comes back', async ({ page }) => {
  test.skip(phase !== 'ready', 'Requires an installed SolidCraft release in the isolated site');
  test.setTimeout(60000);
  await page.goto(`${yfs}/`);
  await expect(page.getByRole('heading', { name: 'SolidCraft', exact: true })).toHaveCount(1);
  await expect(page.getByRole('link', { name: '打开 SolidCraft' })).toBeVisible();
  await page.getByRole('button', { name: 'VectorCraft 详情' }).click();
  const disabled = page.getByRole('dialog', { name: 'VectorCraft' });
  await expect(disabled.getByText('不可用', { exact: true })).toBeVisible();
  await expect(disabled.getByRole('link', { name: '打开 VectorCraft' })).toHaveCount(0);
  await expect(disabled.locator('[data-open][href]')).toHaveCount(0);
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'SolidCraft 详情' }).click();
  await page.getByRole('dialog', { name: 'SolidCraft' }).getByRole('link', { name: '打开 SolidCraft' }).click();
  await expect(page).toHaveURL(`${craft}/solidcraft/`);
  await expect(page).toHaveTitle('SolidCraft');
  await expect(page.locator('#solidcraft_canvas')).toBeVisible({ timeout: 30000 });
  await expect(page.getByText('Loading SolidCraft…', { exact: true })).toBeHidden({ timeout: 30000 });
});

test('uses only YFS administrator authorization for Craft management', async ({ page, context }) => {
  test.skip(!adminPassword || !['ready', 'offline'].includes(phase), 'Requires isolated YFS administrator');
  test.setTimeout(90000);
  const oldAction = `${craft}/admin/api/apps/solidcraft/disable`;
  const action = `${management}/solidcraft`;
  const denied = async () => {
    expect((await page.request.get(management)).status()).toBe(403);
    expect((await page.request.post(action, { form: { action: 'disable' } })).status()).toBe(403);
    expect((await page.request.get(`${craft}/admin/`)).status()).toBe(404);
    expect((await page.request.post(oldAction, { data: {} })).status()).toBe(404);
  };
  await denied();
  await page.goto(`${yfs}/`);
  await openFiles(page);
  await denied();
  await page.goto(settings);
  await expect(page.getByRole('link', { name: 'Craft 管理与更新' })).toHaveCount(0);
  await page.getByLabel('管理员密码').fill(adminPassword);
  await page.getByRole('button', { name: '解锁' }).click();
  await page.getByRole('link', { name: 'Craft 管理与更新' }).click();
  await expect(page).toHaveURL(management);
  await expect(page.getByRole('heading', { name: 'Craft 管理与更新' })).toBeVisible();
  if (phase === 'offline') {
    await expect(page.getByRole('status')).toHaveText('Craft 管理服务不可用。');
    await page.getByRole('link', { name: '服务器设置' }).click();
    await expect(page.getByRole('button', { name: '保存' })).toBeVisible();
  } else {
    const app = page.getByRole('region', { name: 'SolidCraft', exact: true });
    await expect(app.getByRole('button', { name: '检查更新' })).toBeVisible();
    await expect(app.getByRole('button', { name: '立即更新' })).toBeVisible();
    expect((await page.request.post(action, { form: { action: 'disable' } })).status()).toBe(403);
    expect((await page.request.post(oldAction, { data: {} })).status()).toBe(404);
    const hub = await context.newPage();
    await hub.goto(`${yfs}/`);
    const open = hub.getByRole('link', { name: '打开 SolidCraft' });
    await expect(open).toHaveCount(1);
    await app.getByRole('button', { name: '停用' }).click();
    try {
      await expect(open).toHaveCount(0, { timeout: 15000 });
    } finally {
      await expect.poll(async () => {
        await page.goto(management);
        return app.getByRole('button', { name: '启用', exact: true }).count();
      }, { timeout: 15000 }).toBe(1);
      await app.getByRole('button', { name: '启用', exact: true }).click();
    }
    await expect(open).toHaveCount(1, { timeout: 15000 });
    await hub.close();
  }
  await page.goto(`${yfs}/logout`);
  await denied();
});

test('opens the existing PdfCraft bridge, retaining anonymous access, downloads, and YFS saves', async ({ page, context }) => {
  test.skip(phase !== 'ready', 'Requires an installed PdfCraft release in the isolated site');
  test.setTimeout(90000);
  await page.goto(`${craft}/`);
  await expect(page.getByRole('heading', { name: 'PdfCraft', exact: true })).toHaveCount(1);
  await page.getByRole('link', { name: '打开 PdfCraft' }).click();
  await expect(page).toHaveURL(`${craft}/yfs-pdfcraft/`);
  await expect(page.locator('#editor')).toBeVisible();

  const signIn = await context.newPage();
  expect((await signIn.goto(`${yfs}/craft-share/save`)).status()).toBe(403);
  await signIn.goto(`${yfs}/`);
  await openFiles(signIn);
  await signIn.close();
  await page.evaluate(() => {
    window.pdfReady = false;
    const frame = document.querySelector('#editor');
    addEventListener('message', event => {
      if (event.origin === location.origin && event.source === frame.contentWindow && event.data?.type === 'pdfcraft:ready') {
        window.pdfReady = true;
      }
    });
    frame.src = '/pdfcraft/?host=parent&control';
  });
  await page.waitForFunction(() => window.pdfReady);
  await page.evaluate(bytes => document.querySelector('#editor').contentWindow.postMessage({
    type: 'pdfcraft:open', name: 'hub-input.pdf', bytes: new Uint8Array(bytes),
  }, location.origin), fixturePdf());
  await page.frameLocator('#editor').locator('canvas').first().click();
  await page.keyboard.press('Control+s');
  await expect(page.getByRole('dialog')).toBeVisible();
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: '下载到本机' }).click()]);
  expect((await readFile(await download.path())).subarray(0, 5).toString()).toBe('%PDF-');
  const [popup] = await Promise.all([page.waitForEvent('popup'), page.getByRole('button', { name: '保存到 YFS 共享盘' }).click()]);
  const name = `hub-smoke-${Date.now()}.pdf`;
  await popup.locator('#filename').fill(name);
  await popup.getByRole('button', { name: '保存', exact: true }).click();
  await expect(popup.getByText(`已保存：Craft/${name}`)).toBeVisible();
  const header = await popup.evaluate(async name => {
    const saved = await fetch(`/download/Craft/${name}`);
    return saved.ok ? (await saved.text()).slice(0, 5) : null;
  }, name);
  expect(header).toBe('%PDF-');
});
