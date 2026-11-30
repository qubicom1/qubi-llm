import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.jsx'
import './index.css'
// KaTeX 수식 폰트/레이아웃 스타일 (markdown.js 의 $..$ / $$..$$ 렌더링에 필요)
import 'katex/dist/katex.min.css'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
