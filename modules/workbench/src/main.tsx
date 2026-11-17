import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { LoginPage } from './pages/LoginPage'
import { AppShell } from './components/AppShell'
import { HomePage } from './pages/HomePage'
import { SamplesPage } from './pages/SamplesPage'
import { VoiceNotesPage } from './pages/VoiceNotesPage'
import './styles/theme.css'
import './styles/layout.css'
import './styles/workspaces.css'
import './styles/feedback.css'

const isLogin = location.pathname === '/workbench/login'
const isSamples = location.pathname === '/workbench/samples'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {location.pathname === '/voice-notes' ? <VoiceNotesPage /> : isLogin ? <LoginPage /> : (
      <AppShell isSamples={isSamples}>
        {isSamples ? <SamplesPage /> : <HomePage />}
      </AppShell>
    )}
  </StrictMode>,
)
