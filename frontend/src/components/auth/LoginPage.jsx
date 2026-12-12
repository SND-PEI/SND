import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import AuthLayout, { FormField, SubmitButton } from './AuthLayout.jsx'
import { useForm } from '../../utils/useForm.js'
import { validateLogin } from '../../utils/validation.js'
import { loginUser } from '../../api/auth.js'

function LoginPage() {
  const navigate = useNavigate()
  const { fieldProps, handleSubmit } = useForm({ email: '', password: '' }, validateLogin)
  const [loading, setLoading] = useState(false)
  const [loginError, setLoginError] = useState('')

  async function onValid({ email, password }) {
    if (loading) return

    setLoading(true)
    setLoginError('')

    try {
      const result = await loginUser(email, password)

      sessionStorage.setItem('snd_access_token', result.access_token)

      navigate('/chat', {replace: true})
    } catch (error) {
      setLoginError(
        error.status === 401
          ? 'Invalid email or password'
          : 'Failed to log in. Please try again.'
      )
    } finally {
      setLoading(false)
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
        {loginError && <p role="alert" className="field-error">{loginError}</p>}
        <SubmitButton>
          {loading ? 'Logging in...' : 'Log in'}
        </SubmitButton>
      </form>
    </AuthLayout>
  )
}

export default LoginPage
