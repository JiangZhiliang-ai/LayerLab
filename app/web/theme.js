// Applies the saved light/dark choice, or the dark default, before the page paints.
// A separate file because the studio's Content-Security-Policy blocks inline scripts.
;(() => {
  const key = "layerlab.theme"
  const saved = () => {
    try {
      const value = localStorage.getItem(key)
      return value === "light" || value === "dark" ? value : null
    } catch {
      return null
    }
  }
  const apply = (theme) => {
    document.documentElement.dataset.theme = theme
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "dark" ? "#0e1016" : "#fbfcfd")
    window.dispatchEvent(new CustomEvent("layerlab-theme", { detail: theme }))
  }
  window.layerlabTheme = {
    get: () => document.documentElement.dataset.theme,
    set(theme) {
      try {
        localStorage.setItem(key, theme)
      } catch {}
      apply(theme)
    },
  }
  apply(saved() || "dark")
})()
