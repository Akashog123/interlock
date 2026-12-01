import { StrictMode } from 'react'
import { MotionConfig } from 'motion/react'
import { createRoot } from 'react-dom/client'
import './styles/fonts/fonts.css' // self-hosted: no requests leave the machine
import './styles/index.css'
import App from './app/app.tsx'
import { AppDataProvider } from './app/app-data.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {/* Honour the OS reduced-motion setting in JS animations too (CSS has its own guard). */}
    <MotionConfig reducedMotion="user"><AppDataProvider><App /></AppDataProvider></MotionConfig>
  </StrictMode>,
)
