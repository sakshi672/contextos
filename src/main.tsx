import React from 'react'
import ReactDOM from 'react-dom/client'
import './theme'
import AuthGate from './AuthGate'
import './theme-tokens.css'
import './styles.css'
import './auth.css'
import './views.css'

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode><AuthGate /></React.StrictMode>,
)
