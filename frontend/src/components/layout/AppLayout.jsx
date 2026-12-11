import { useSession } from '../../utils/useSession.js'
import { logout } from '../../utils/session.js'
import { useRef, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import Icon from '../Icon.jsx'
import ThemeToggle from '../ThemeToggle.jsx'
import logo from '../../assets/logo.png'
import { currentUser } from '../../data/mock.js'
import { useConversations } from '../../utils/useConversations.js'
import { useNetworks } from '../../utils/useNetworks.js'
import './layout.css'

function AppLayout() {
  const session = useSession()
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const menuButtonRef = useRef(null)
  const chat = useConversations()
  const networks = useNetworks()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const pageTitle = pathname.startsWith('/diagnosis') ? 'Diagnosis' : pathname.startsWith('/implementations') ? 'Implementations' : 'Chat'

  function newChat() {
    setMobileOpen(false)
    navigate('/chat')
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
            {networks.networks.length > 0 && (
              <span className="nav-count label">{networks.networks.length}</span>
            )}
          </NavLink>
          <NavLink to="/diagnosis" className="nav-item" onClick={() => setMobileOpen(false)}>
            <Icon name="layers" /><span className="label">Diagnosis</span>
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
              {session.token ? 'Connected workspace' : 'Demo workspace'}
            </span>
            <span className="muted">{session.token ? 'API session active' : 'Simulation only'}</span>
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
              <span className="avatar">{session.email ? session.email.slice(0, 2).toUpperCase() : currentUser.initials}</span>
              <span className="user-info label">
                <strong>{session.email || currentUser.name}</strong>
                <span>{currentUser.role}</span>
              </span>
              <span className="label">
                <Icon name="chevronDown" size={16} />
              </span>
            </button>
            {menuOpen && (
              <div className="user-dropdown" id="user-dropdown">
                <button type="button" onClick={() => {
                  logout().catch(() => {})
                  navigate('/login')
                }}>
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
          <Outlet context={{ ...chat, networks }} />
        </main>
      </div>
    </div>
  )
}

export default AppLayout
