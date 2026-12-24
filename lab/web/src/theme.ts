export type Theme = 'light' | 'dark' | 'auto'
/** Night is the default, as on a flight deck. */
export function currentTheme(): Theme {
  try { const t = localStorage.getItem('theme'); return t === 'light' || t === 'auto' ? t : 'dark' } catch { return 'dark' }
}
export function setTheme(t: Theme) {
  document.documentElement.dataset.theme = t
  try { localStorage.setItem('theme', t) } catch { /* private browsing: the choice lasts for this page */ }
}
