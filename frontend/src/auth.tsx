import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { api, getToken, setHooks, setToken } from './api';
import type { User } from './types';

interface Ctx {
  user: User | null; locked: boolean;
  login: (u: string, p: string) => Promise<void>; logout: () => Promise<void>;
  unlock: (p: string) => Promise<void>;
  ready: boolean;
}
const AuthCtx = createContext<Ctx>(null as unknown as Ctx);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(() => {
    try { return JSON.parse(sessionStorage.getItem('thadayam.user') || 'null'); } catch { return null; }
  });
  const [locked, setLocked] = useState(false);
  const [ready, setReady] = useState(!getToken());
  const inactivity = useRef(Number(sessionStorage.getItem('thadayam.inact') || 30));
  const lastActive = useRef(Date.now());
  const lastPing = useRef(0);

  const clear = useCallback(() => {
    setToken(null); sessionStorage.removeItem('thadayam.user'); setUser(null); setLocked(false);
  }, []);

  useEffect(() => {
    setHooks({ onLocked: () => setLocked(true), onUnauthorized: clear });
    if (getToken()) api.get<User>('/me').then(u => { setUser(u); }).catch(e => { if ((e as { status?: number }).status !== 423) clear(); }).finally(() => setReady(true));
  }, [clear]);

  // activity tracking + ping every 60s while the user is active
  useEffect(() => {
    if (!user) return;
    const mark = () => { lastActive.current = Date.now(); };
    const evs = ['mousemove', 'keydown', 'click', 'scroll', 'touchstart'];
    evs.forEach(e => window.addEventListener(e, mark, { passive: true }));
    const iv = window.setInterval(() => {
      const now = Date.now();
      const idleMs = now - lastActive.current;
      if (locked) return;
      if (idleMs < 60_000 && now - lastPing.current >= 59_000) {
        lastPing.current = now;
        api.post('/auth/ping').catch(() => undefined);
      } else if (idleMs > inactivity.current * 60_000) {
        setLocked(true);
      }
    }, 5_000);
    return () => { evs.forEach(e => window.removeEventListener(e, mark)); window.clearInterval(iv); };
  }, [user, locked]);

  const login = useCallback(async (username: string, password: string) => {
    const r = await api.post<{ token: string; user: User; inactivity_minutes?: number }>('/auth/login', { username, password });
    setToken(r.token);
    sessionStorage.setItem('thadayam.user', JSON.stringify(r.user));
    if (r.inactivity_minutes) { inactivity.current = r.inactivity_minutes; sessionStorage.setItem('thadayam.inact', String(r.inactivity_minutes)); }
    lastActive.current = Date.now();
    setUser(r.user); setLocked(false);
  }, []);
  const logout = useCallback(async () => { try { await api.post('/auth/logout'); } catch { /* ignore */ } clear(); }, [clear]);
  const unlock = useCallback(async (password: string) => {
    await api.post('/auth/unlock', { password });
    lastActive.current = Date.now(); setLocked(false);
  }, []);

  const v = useMemo(() => ({ user, locked, login, logout, unlock, ready }), [user, locked, login, logout, unlock, ready]);
  return <AuthCtx.Provider value={v}>{children}</AuthCtx.Provider>;
}
export const useAuth = () => useContext(AuthCtx);
