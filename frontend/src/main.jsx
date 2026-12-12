import React from 'react'
import { createRoot } from 'react-dom/client'
import { ThemeProvider, createTheme, CssBaseline } from '@mui/material'
import App from './App.jsx'

const theme = createTheme({
  palette: { mode: 'light', primary: { main: '#4f46e5' }, secondary: { main: '#0ea5e9' },
    background: { default: '#f4f6fb', paper: '#fff' }, success: { main: '#16a34a' }, warning: { main: '#d97706' }, error: { main: '#dc2626' } },
  shape: { borderRadius: 12 },
  typography: { fontFamily: 'Inter, system-ui, sans-serif', h6: { fontWeight: 600 } },
  components: { MuiCard: { styleOverrides: { root: { boxShadow: '0 1px 3px rgba(16,24,40,.08)', border: '1px solid #e7eaf3' } } } },
})
createRoot(document.getElementById('root')).render(<ThemeProvider theme={theme}><CssBaseline /><App /></ThemeProvider>)
