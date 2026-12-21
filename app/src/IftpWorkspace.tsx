import { Calculator, Download } from 'lucide-react'
import type { ReactNode } from 'react'
import { navItems } from './lib/iftpNavigation'
import type { ScreenKey } from './screens/IftpScreens'
import './App.css'

export default function IftpWorkspace({ screen, navigate, name, onExport, children }: {
  screen: ScreenKey | null; navigate: (screen: ScreenKey) => void; name: string
  onExport?: () => void; children: ReactNode
}) {
  return <div className={`terminal-app${onExport ? '' : ' terminal-app-directory'}`}>
    <header className="app-header">
      <div className="brand-row">
        <button className="brand" onClick={() => navigate('overview')} aria-label="Открыть инвестиционный обзор"><span>КОНТУР</span><small>IFTP / PROJECT FINANCE</small></button>
      </div>
      <nav className="top-navigation" aria-label="Разделы финансовой модели">{navItems.map(item =>
        <button key={item.id} className={screen === item.id ? 'active' : ''} onClick={() => navigate(item.id)}
          aria-current={screen === item.id ? 'page' : undefined}><small>{item.code}</small>{item.label}</button>)}</nav>
      <div className="service-bar">
        <div className="service-project"><strong>{name}</strong></div>
        <span className="status-badge status-draft"><span className="status-dot" />Исследовательская модель</span>
        {onExport && <button className="button secondary export-service" onClick={onExport}><Download size={14} />Экспорт</button>}
        {onExport && <button className="button primary recalculate-button" onClick={() => navigate('plan')}><Calculator size={15} />Параметры расчёта</button>}
      </div>
    </header>
    <div className="app-main"><div className="page-content iftp-page">{children}</div></div>
  </div>
}
