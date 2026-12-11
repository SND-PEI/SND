import { useState } from 'react'
import { NavLink } from 'react-router-dom'
import Icon from '../Icon.jsx'
import ThemeToggle from '../ThemeToggle.jsx'
import logo from '../../assets/logo.png'
import './auth.css'

function AuthLayout({ heading, subheading, children }) {
  return (
    <main className="auth-page">
      <section className="auth-card">
        <div className="auth-theme-toggle">
          <ThemeToggle />
        </div>
        <header className="auth-header">
          <img className="logo-badge" src={logo} alt="SND logo" width="72" height="72" />
          <h1 className="auth-brand">SND: Self Network Deployer</h1>
          {heading && <h2 className="auth-heading">{heading}</h2>}
          {subheading && <p className="auth-subheading">{subheading}</p>}
        </header>

        <nav className="auth-tabs" aria-label="Authentication">
          <NavLink to="/login" className="auth-tab">
            Log In
          </NavLink>
          <NavLink to="/signup" className="auth-tab">
            Create Account
          </NavLink>
        </nav>

        <p className="auth-required-note">All fields are required.</p>
        {children}

        <p className="auth-footnote">
          <Icon name="lock" size={12} />
          Frontend prototype. No real networks are deployed.
        </p>
      </section>
    </main>
  )
}

export function FormField({ label, hint, error, type = 'text', showToggle = true, ...inputProps }) {
  const [visible, setVisible] = useState(false)
  const hasToggle = type === 'password' && showToggle
  const hintId = `${inputProps.id}-hint`
  const errorId = `${inputProps.id}-error`
  const describedBy = [hint && hintId, error && errorId].filter(Boolean).join(' ')

  return (
    <div className="field">
      <label htmlFor={inputProps.id}>{label}</label>
      {hint && (
        <p id={hintId} className="field-hint">
          {hint}
        </p>
      )}
      <div className="input-wrap">
        <input
          {...inputProps}
          type={hasToggle && visible ? 'text' : type}
          className={`input${hasToggle ? ' input--with-toggle' : ''}`}
          aria-required="true"
          aria-invalid={Boolean(error)}
          aria-describedby={describedBy || undefined}
        />
        {hasToggle && (
          <button
            type="button"
            className="password-toggle"
            onClick={() => setVisible((v) => !v)}
            aria-label={visible ? 'Hide password' : 'Show password'}
          >
            <Icon name={visible ? 'eyeOff' : 'eye'} />
          </button>
        )}
      </div>
      {error && (
        <p id={errorId} className="field-error">
          {error}
        </p>
      )}
    </div>
  )
}

export function SubmitButton({ children, disabled = false }) {
  return (
    <button type="submit" className="btn-primary" disabled={disabled}>
      {children}
      <Icon name="chevronRight" />
    </button>
  )
}

export default AuthLayout
