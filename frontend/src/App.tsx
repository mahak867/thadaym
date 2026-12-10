import { useState, type FormEvent } from 'react';
import { Navigate, NavLink, Route, Routes } from 'react-router-dom';
import { useAuth } from './auth';
import { useI18n } from './i18n';
import { Field, Spinner, useToast } from './components/ui';
import CaseList from './screens/CaseList';
import Workspace from './screens/Workspace';
import Admin from './screens/Admin';
import System from './screens/System';

function LangToggle() {
  const { lang, setLang } = useI18n();
  return (
    <div className="lang-toggle" role="group" aria-label="Language">
      <button aria-pressed={lang === 'ta'} onClick={() => setLang('ta')}>TA</button>
      <button aria-pressed={lang === 'en'} onClick={() => setLang('en')}>EN</button>
    </div>
  );
}

function Login() {
  const { t } = useI18n(); const { login } = useAuth(); const { push } = useToast();
  const [u, setU] = useState(''); const [p, setP] = useState(''); const [busy, setBusy] = useState(false); const [err, setErr] = useState('');
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr('');
    try { await login(u.trim(), p); } catch (x) {
      const st = (x as { status?: number }).status;
      if (st === 401 || st === 400 || st === 403) setErr(t('login_failed')); else push('error', t('err_network'));
    } finally { setBusy(false); }
  };
  return (
    <div className="login-wrap">
      <div className="login-top"><span className="offline-badge">{t('offline_short')}</span><LangToggle /></div>
      <form className="login-card" onSubmit={submit}>
        <div className="login-brand">தடயம் · Thadayam<small>{t('app_tag')}</small></div>
        <h2 style={{ margin: '22px 0 12px' }}>{t('login_title')}</h2>
        <Field label={t('username')}><input type="text" autoFocus autoComplete="username" value={u} onChange={e => setU(e.target.value)} required /></Field>
        <Field label={t('password')}><input type="password" autoComplete="current-password" value={p} onChange={e => setP(e.target.value)} required /></Field>
        {err && <div className="errbox" role="alert">{err}</div>}
        <button className="btn btn-primary" style={{ width: '100%', padding: '10px' }} disabled={busy}>{t('login')}</button>
        <p className="muted small" style={{ marginTop: 14 }}>{t('login_note')}</p>
        <p className="small" style={{ marginTop: 6, color: '#1c6b45', fontWeight: 600 }}>● {t('offline_badge')}</p>
      </form>
    </div>
  );
}

function LockScreen() {
  const { t } = useI18n(); const { unlock, logout } = useAuth();
  const [p, setP] = useState(''); const [err, setErr] = useState(''); const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr('');
    try { await unlock(p); setP(''); } catch { setErr(t('unlock_failed')); } finally { setBusy(false); }
  };
  return (
    <div className="lock" role="alertdialog" aria-modal="true">
      <form className="lock-card" onSubmit={submit}>
        <h2>🔒 {t('locked_title')}</h2>
        <p className="muted">{t('locked_msg')}</p>
        <Field label={t('password')}><input type="password" autoFocus value={p} onChange={e => setP(e.target.value)} autoComplete="current-password" /></Field>
        {err && <div className="errbox" role="alert">{err}</div>}
        <div className="row">
          <button className="btn btn-primary" disabled={busy || !p}>{t('unlock')}</button>
          <button type="button" className="btn btn-ghost" onClick={logout}>{t('logout')}</button>
        </div>
      </form>
    </div>
  );
}

export default function App() {
  const { user, ready, locked, logout } = useAuth();
  const { t } = useI18n();
  if (!ready) return <Spinner label={t('loading')} />;
  if (!user) return <Login />;
  const isAdmin = user.role === 'ADMIN';
  return (
    <div className="app">
      <header className="topbar">
        <a className="brand" href="/">தடயம் <small>Thadayam</small></a>
        <nav className="nav">
          {!isAdmin && <NavLink to="/cases">{t('nav_cases')}</NavLink>}
          {isAdmin && <NavLink to="/admin">{t('nav_admin')}</NavLink>}
          <NavLink to="/system">{t('nav_system')}</NavLink>
        </nav>
        <span className="spacer" />
        <span className="offline-badge" title={t('offline_badge')}>{t('offline_badge')}</span>
        <LangToggle />
        <div className="userbox"><div><b>{user.full_name || user.username}</b>{t(user.role === 'ADMIN' ? 'role_ADMIN' : 'role_IO')}</div>
          <button className="btn btn-sm" onClick={logout}>{t('logout')}</button></div>
      </header>
      <main className="main">
        <Routes>
          {!isAdmin && <Route path="/cases" element={<CaseList />} />}
          {!isAdmin && <Route path="/cases/:id/*" element={<Workspace />} />}
          {isAdmin && <Route path="/admin" element={<Admin />} />}
          <Route path="/system" element={<System />} />
          <Route path="*" element={<Navigate to={isAdmin ? '/admin' : '/cases'} replace />} />
        </Routes>
      </main>
      {locked && <LockScreen />}
    </div>
  );
}
