import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css' // CSS de la maquette, tel quel
import './theme.css' // personnalisation Fragrancia (quiet luxury automnal autour du prune), par-dessus
import App from './App.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
