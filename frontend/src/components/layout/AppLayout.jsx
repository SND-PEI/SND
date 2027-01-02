import { useCallback, useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import Icon from '../Icon.jsx'
import ThemeToggle from '../ThemeToggle.jsx'
import logo from '../../assets/logo.png'
import { getCurrentUser } from '../../api/users.js'
import { useConversations } from '../../utils/useConversations.js'
import { listDeployments } from '../../api/deployments.js'
import { listSavedNetworks } from '../../api/savedNetworks.js'
import { logoutUser } from '../../api/auth.js'
import './layout.css'

function AppLayout() {
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [user, setUser] = useState(null)
  const [profileError, setProfileError] = useState(null)
  // The user's deployments, polled here once for the sidebar count and the Implementations page.
  const [deployments, setDeployments] = useState({ items: [], loading: true, error: '' })
  // Networks the user saved: the chat shows which plans are saved, the Implementations page lists them.
  const [saved, setSaved] = useState({ items: [], loading: true, error: '' })
  const navigate = useNavigate()

  useEffect(() => {
    let active = true

    getCurrentUser()
      .then((user) => {
        if (active) setUser(user)
      })
      .catch((error) => {
        if (!active) return

        if (error.status === 401) {
          sessionStorage.removeItem('snd_access_token')
          navigate('/login', { replace: true })
        } else {
          setProfileError(true)
        }
      })

    return () => {
      active = false
    }
  }, [navigate])

  const menuButtonRef = useRef(null)
  const chat = useConversations()
  const { pathname } = useLocation()
  const pageTitle = pathname.startsWith('/implementations') ? 'Implementations' : 'Chat'

  const refreshDeployments = useCallback(async () => {
    try {
      const items = await listDeployments()
      setDeployments({ items, loading: false, error: '' })
    } catch (error) {
      setDeployments((current) => ({
        ...current,
        loading: false,
        error: `Failed to load deployments (HTTP ${error.status ?? 'unknown'}).`,
      }))
    }
  }, [])

  useEffect(() => {
    let active = true
    let timerId

    async function poll() {
      await refreshDeployments()
      if (active) timerId = setTimeout(poll, 5000)
    }

    poll()
    return () => {
      active = false
      clearTimeout(timerId)
    }
  }, [refreshDeployments])

  const refreshSavedNetworks = useCallback(async () => {
    try {
      const items = await listSavedNetworks()
      setSaved({ items, loading: false, error: '' })
    } catch (error) {
      setSaved((current) => ({
        ...current,
        loading: false,
        error: `Failed to load saved networks (HTTP ${error.status ?? 'unknown'}).`,
      }))
    }
  }, [])

  useEffect(() => {
    refreshSavedNetworks()
  }, [refreshSavedNetworks])

  // A deployment that failed before making any VM is not a network: not listed.
  const networks = deployments.items.filter((d) => !(d.status === 'failed' && d.nodes.length === 0))
  const deploymentCount = networks.filter((d) => d.status !== 'stopped').length

  function newChat() {
    setMobileOpen(false)
    navigate('/chat')
  }

  async function handleLogout() {
    try {
      await logoutUser()
    } catch (error) {
      console.error('Failed to revoke session: ', error)
    } finally {
      sessionStorage.removeItem('snd_access_token')
      navigate('/login', { replace: true })
    }
  }

  return (
    <div className={`app${collapsed ? ' app--collapsed' : ''}`}>
      <a href="#main-content" className="skip-link">
        Skip to content
      </a>
      <aside className={`sidebar${mobileOpen ? ' sidebar--open' : ''}`}>
        <div className="sidebar-header">
          <img className="logo-badge" src={logo} alt="" width="32" height="32" />
          <div className="sidebar-brand label">
            <strong>SND</strong>
            <span>Self Network Deployer</span>
          </div>
          <button
            type="button"
            className="icon-btn sidebar-toggle"
            onClick={() => setCollapsed((c) => !c)}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            <Icon name="sidebar" />
          </button>
        </div>

        <button type="button" className="new-chat-btn" onClick={newChat}>
          <Icon name="plus" />
          <span className="label">New Chat</span>
        </button>

        <nav className="sidebar-nav">
          <NavLink to="/chat" className="nav-item" onClick={() => setMobileOpen(false)}>
            <Icon name="message" />
            <span className="label">Chat</span>
          </NavLink>
          <NavLink to="/implementations" className="nav-item" onClick={() => setMobileOpen(false)}>
            <Icon name="layers" />
            <span className="label">Implementations</span>
            {deploymentCount > 0 && (
              <span className="nav-count label">{deploymentCount}</span>
            )}
          </NavLink>
        </nav>

        {chat.conversations.length > 0 && (
          <section className="sidebar-history label">
            <h2>Recent conversations</h2>
            <ul>
              {chat.conversations.map((c) => (
                <li key={c.id}>
                  <NavLink
                    to={`/chat/${c.id}`}
                    className="history-item"
                    title={c.title}
                    onClick={() => setMobileOpen(false)}
                  >
                    <Icon name="message" size={15} />
                    <span>{c.title}</span>
                  </NavLink>
                </li>
              ))}
            </ul>
          </section>
        )}

        <div className="sidebar-footer">
          <div className="workspace-status label">
            <span>
              <span className="status-dot" />
              SND workspace
            </span>
            <span className="muted">Prototype Environment</span>
          </div>

          <div
            className="user-menu"
            onKeyDown={(e) => {
              if (e.key === 'Escape' && menuOpen) {
                setMenuOpen(false)
                menuButtonRef.current.focus()
              }
            }}
          >
            <button
              ref={menuButtonRef}
              type="button"
              className="user-card"
              onClick={() => setMenuOpen((o) => !o)}
              aria-expanded={menuOpen}
              aria-controls="user-dropdown"
            >
              <span className="avatar">
                {user?.email?.charAt(0).toUpperCase() || '?'}
              </span>
              <span className="user-info label">
                <strong>
                  {user?.email ?? (profileError ? 'Profile unavailable' : 'Loading...')}
                </strong>
              </span>
              <span className="label">
                <Icon name="chevronDown" size={16} />
              </span>
            </button>
            {menuOpen && (
              <div className="user-dropdown" id="user-dropdown">
                <button type="button" onClick={handleLogout}>
                  <Icon name="logout" size={16} />
                  Log out
                </button>
              </div>
            )}
          </div>
        </div>
      </aside>

      {mobileOpen && <div className="sidebar-backdrop" onClick={() => setMobileOpen(false)} />}

      <div className="main">
        <header className="topbar">
          <button
            type="button"
            className="icon-btn mobile-menu-btn"
            onClick={() => setMobileOpen(true)}
            aria-label="Open sidebar"
          >
            <Icon name="menu" />
          </button>
          <nav className="breadcrumb" aria-label="Breadcrumb">
            <span>Workspace</span>
            <Icon name="chevronRight" size={14} />
            <span className="breadcrumb-current">{pageTitle}</span>
          </nav>
          <span className="env-badge">
            <span className="status-dot" />
            Prototype environment
          </span>
          <ThemeToggle />
        </header>

        <main className="content" id="main-content" tabIndex={-1}>
          <Outlet
            context={{
              ...chat,
              user,
              networks,
              deploymentsLoading: deployments.loading,
              deploymentsError: deployments.error,
              refreshDeployments,
              saved,
              refreshSavedNetworks,
            }}
          />
        </main>
      </div>
    </div>
  )
}

export default AppLayout
