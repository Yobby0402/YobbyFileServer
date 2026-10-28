export function readPreference(key: string) {
  try { return localStorage.getItem(`yobboy.workbench.${key}`) } catch { return null }
}

export function savePreference(key: string, value: string) {
  try { localStorage.setItem(`yobboy.workbench.${key}`, value) } catch { /* Current page remains usable. */ }
}
