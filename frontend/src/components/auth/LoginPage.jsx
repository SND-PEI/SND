import { useState } from 'react'
import { useLocation } from 'react-router-dom'
import { login } from '../../utils/session.js'
import { useNavigate } from 'react-router-dom'
import AuthLayout, { FormField, SubmitButton } from './AuthLayout.jsx'
import { useForm } from '../../utils/useForm.js'
import { validateLogin } from '../../utils/validation.js'

function LoginPage() {
  const navigate = useNavigate()
  const { fieldProps, handleSubmit } = useForm({ email: '', password: '' }, validateLogin)

  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const location = useLocation()

  async function onValid({ email, password }) {
    setBusy(true)
    setError('')
    try {
      await login(email, password)
      navigate(location.state?.from?.startsWith('/diagnosis') ? '/diagnosis' : '/implementations')
    } catch (reason) {
      setError(reason.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout>
      <form className="auth-form" onSubmit={handleSubmit(onValid)} noValidate>
        <FormField
          label="Email address"
          type="email"
          placeholder="you@example.com"
          autoComplete="email"
          {...fieldProps('email')}
        />
        <FormField
          label="Password"
          type="password"
          placeholder="Enter your password"
          autoComplete="current-password"
          {...fieldProps('password')}
        />
        {error && <p role="alert">{error}</p>}
        <SubmitButton disabled={busy}>{busy ? 'Signing in…' : 'Log In'}</SubmitButton>
      </form>
    </AuthLayout>
  )
}

export default LoginPage
