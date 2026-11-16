import { useEffect, useState } from 'react'
import Icon from './Icon.jsx'

function ThemeToggle() {
  const [theme, setTheme] = useState(() => {
    const current = document.documentElement.dataset.theme
    if (current) return current
    try {
      return localStorage.getItem('snd-theme') === 'light' ? 'light' : 'dark'
    } catch {
      return 'dark'
    }
  })

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    try {
      localStorage.setItem('snd-theme', theme)
    } catch {
      // O tema continua a funcionar quando o armazenamento está bloqueado.
    }
  }, [theme])

  const label = theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'

  return (
    <button
      type="button"
      className="theme-toggle"
      aria-label={label}
      title={label}
      onClick={() => setTheme((current) => current === 'dark' ? 'light' : 'dark')}
    >
      <Icon name={theme === 'dark' ? 'sun' : 'moon'} size={20} />
    </button>
  )
}

export default ThemeToggle
