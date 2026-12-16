import { useState } from 'react'
import { FolderCog, Info, LogOut, Monitor, Shield, UserRound } from 'lucide-react'
import { useOutletContext } from 'react-router-dom'
import { Notice } from '../components/WorkspaceUI'
import { useAuth } from '../context/useAuth'
import { workspaceContexts } from '../services/workspaces'

function SettingsSection({ icon: Icon, title, children }) {
  return <section className="ws-card ws-setting-section">
    <h2 className="ws-icon-title"><Icon aria-hidden="true" />{title}</h2>
    {children}
  </section>
}

export default function Settings() {
  const { user, signOut } = useAuth()
  const { preferences, updatePreferences } = useOutletContext()
  const [feedback, setFeedback] = useState(null)

  function change(key, value) {
    try {
      updatePreferences({ [key]: value })
      setFeedback({ text: 'Preference saved in this browser.' })
    } catch {
      setFeedback({ text: 'This browser could not save your preference.', error: true })
    }
  }

  return <div className="ws-settings ws-stack">
    <header><h1>Settings</h1><p className="ws-muted">Manage your interface and workspace defaults.</p></header>
    {feedback && <Notice tone={feedback.error ? 'error' : 'info'}>{feedback.text}</Notice>}
    <SettingsSection icon={UserRound} title="Account & profile">
      <dl className="ws-details"><div><dt>Signed-in email</dt><dd>{user.email || 'Unavailable'}</dd></div></dl>
      <div className="ws-setting-row"><p>End your current session on this device.</p><button className="button button-outline" onClick={signOut}><LogOut /> Sign out</button></div>
    </SettingsSection>
    <SettingsSection icon={Monitor} title="Appearance">
      <div className="ws-setting-row"><div><h3>Theme</h3><p>Saransh uses a light theme.</p></div><span className="ws-status">Light</span></div>
      <label className="ws-setting-row"><span>Interface density</span><select value={preferences.density} onChange={(event) => change('density', event.target.value)}><option value="comfortable">Comfortable</option><option value="compact">Compact</option></select></label>
    </SettingsSection>
    <SettingsSection icon={FolderCog} title="Workspace preferences">
      <label className="ws-setting-row"><span>Default workspace context</span><select value={preferences.defaultContext} onChange={(event) => change('defaultContext', event.target.value)}>{workspaceContexts.map((context) => <option key={context}>{context}</option>)}</select></label>
      <label className="ws-setting-row"><span>Default workspace history view</span><select value={preferences.historyView} onChange={(event) => change('historyView', event.target.value)}><option value="list">List</option><option value="grid">Grid</option></select></label>
    </SettingsSection>
    <SettingsSection icon={Shield} title="Privacy & data">
      <p>Workspace files and preferences are saved in this browser profile. Clearing site data removes these local copies.</p>
    </SettingsSection>
    <SettingsSection icon={Info} title="Application">
      <p><strong>Saransh</strong> · AI Document Intelligence</p><p>Demo workspaces contain fictional documents and sample results. Analysis for your own files requires a connected processing service.</p>
    </SettingsSection>
  </div>
}
