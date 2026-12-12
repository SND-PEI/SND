import { Navigate, Route, Routes } from 'react-router-dom'
import LoginPage from './components/auth/LoginPage.jsx'
import SignupPage from './components/auth/SignupPage.jsx'
import AppLayout from './components/layout/AppLayout.jsx'
import ChatPage from './components/chat/ChatPage.jsx'
import ImplementationsPage from './components/implementations/ImplementationsPage.jsx'
import DiagnosisPage from './components/diagnosis/DiagnosisPage.jsx'

function RequireAuth({ children })  {
  const token = sessionStorage.getItem('snd_access_token')

  if (!token) {
    return <Navigate to="/login" replace />
  }

  return children
}

function App() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/login" replace />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/signup" element={<SignupPage />} />
      <Route element={
        <RequireAuth>
          <AppLayout />
        </RequireAuth>
      }
      >
        <Route path="/chat" element={<ChatPage />} />
        <Route path="/chat/:id" element={<ChatPage />} />
        <Route path="/diagnosis" element={<DiagnosisPage />} />
        <Route path="/implementations" element={<ImplementationsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/login" replace />} />
    </Routes>
  )
}

export default App
