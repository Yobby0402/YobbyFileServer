import { test, expect } from '@playwright/test'
import { login } from './helpers'

test.use({ hasTouch: true })

for (const width of [375, 768, 1440]) {
  for (const theme of ['light', 'dark'] as const) {
    test(`${width}px ${theme}: local resources, usable navigation, no overflow, and reduced motion`, async ({ page }) => {
      const errors: string[] = []
      const externalRequests: string[] = []
      page.on('pageerror', error => errors.push(error.message))
      page.on('requestfailed', request => errors.push(`${request.method()} ${request.url()}`))
      await page.route('**/*', route => new URL(route.request().url()).hostname === '127.0.0.1' ? route.continue() : route.abort())
      page.on('request', request => {
        if (new URL(request.url()).hostname !== '127.0.0.1') externalRequests.push(request.url())
      })
      await page.setViewportSize({ width, height: 900 })
      await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
      await login(page)
      await expect(page.getByRole('button', { name: `切换为${theme === 'dark' ? '浅' : '深'}色主题` })).toBeVisible()
      const workspaces = page.getByRole('region', { name: '你的工作区 06' })
      await expect(workspaces.getByRole('link')).toHaveCount(6)
      await expect(workspaces.getByRole('link').last()).toBeVisible()
      if (width < 900) {
        const toggle = page.getByRole('button', { name: '切换导航' })
        await toggle.tap()
        await expect(page.getByRole('navigation', { name: '主导航' })).toBeVisible()
        await expect(page.getByRole('button', { name: '关闭导航面板' })).toBeFocused()
        await page.keyboard.press('Escape')
        await expect(toggle).toBeFocused()
      }
      await page.getByRole('link', { name: '探索新版体验' }).tap()
      await expect(page.getByRole('heading', { name: '交互样例', exact: true })).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
      expect(await page.getByRole('main').evaluate(element => element.getAnimations({ subtree: true }).some(animation => animation.playState === 'running'))).toBe(false)
      expect(errors).toEqual([])
      expect(externalRequests).toEqual([])
    })
  }
}
