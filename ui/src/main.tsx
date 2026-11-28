import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles/index.css'
import App from './app/app.tsx'
import { AppDataProvider } from './app/app-data.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AppDataProvider><App /></AppDataProvider>
  </StrictMode>,
)
