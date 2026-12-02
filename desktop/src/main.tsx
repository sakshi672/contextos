import React from 'react'
import ReactDOM from 'react-dom/client'
import { applyTheme, type ThemeChoice } from '../../src/theme'
import '../../src/theme-tokens.css'
import '../../src/views.css'
import './palette.css'
import { Palette } from './Palette'

// The palette has its own stored theme; by default it follows the system setting.
applyTheme((localStorage.getItem('contextos-theme') as ThemeChoice) || 'system')

ReactDOM.createRoot(document.getElementById('root')!).render(<React.StrictMode><Palette /></React.StrictMode>)
