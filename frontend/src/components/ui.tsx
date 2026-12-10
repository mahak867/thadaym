import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError } from '../api';
import { useI18n, useTx } from '../i18n';
import { shortHash } from '../util';

// ---------- toasts ----------
interface Toast { id: number; kind: 'error' | 'ok' | 'info'; msg: string }
const ToastCtx = createContext<{ push: (kind: Toast['kind'], msg: string) => void; error: (e: unknown) => void }>(null as never);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const { t } = useI18n();
  const push = useCallback((kind: Toast['kind'], msg: string) => {
    const id = Date.now() + Math.random();
    setItems(a => [...a, { id, kind, msg }]);
    setTimeout(() => setItems(a => a.filter(x => x.id !== id)), 6000);
  }, []);
  const error = useCallback((e: unknown) => {
    if (e instanceof ApiError) {
      if (e.status === 423) return;
      if (e.status === 503) return push('error', t('err_unavailable'));
      if (e.status === 0) return push('error', t('err_network'));
      if (e.status === 403) return push('error', t('err_forbidden'));
      return push('error', e.message);
    }
    push('error', e instanceof Error ? e.message : t('error_generic'));
  }, [push, t]);
  return (
    <ToastCtx.Provider value={{ push, error }}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {items.map(x => <div key={x.id} className={'toast toast-' + x.kind}>{x.msg}</div>)}
      </div>
    </ToastCtx.Provider>
  );
}
export const useToast = () => useContext(ToastCtx);

// ---------- chips ----------
export function Chip({ tone = 'neutral', children, title }: { tone?: 'neutral' | 'ok' | 'warn' | 'bad' | 'info'; children: ReactNode; title?: string }) {
  return <span className={'chip chip-' + tone} title={title}>{children}</span>;
}
export function StatusChip({ status, reason }: { status: string; reason?: string | null }) {
  const tx = useTx();
  const tone = ({ READY: 'info', PARSED: 'ok', NEEDS_OCR: 'warn', UNSUPPORTED: 'neutral', FAILED: 'bad' } as Record<string, 'info' | 'ok' | 'warn' | 'neutral' | 'bad'>)[status] || 'neutral';
  return <Chip tone={tone} title={reason || undefined}>{tx('fs', status)}{reason ? ' ⓘ' : ''}</Chip>;
}

// ---------- hash ----------
export function HashCell({ hash }: { hash?: string | null }) {
  const { t } = useI18n(); const { push } = useToast();
  if (!hash) return <>—</>;
  const copy = async () => {
    try { await navigator.clipboard.writeText(hash); } catch {
      const ta = document.createElement('textarea'); ta.value = hash; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove();
    }
    push('ok', t('copied'));
  };
  return (
    <span className="hash" title={hash}>
      <code>{shortHash(hash)}</code>
      <button className="icon-btn" onClick={copy} aria-label={t('copy')} title={t('copy')}>⧉</button>
    </span>
  );
}

// ---------- drawer / modal ----------
export function Drawer({ title, onClose, children, wide }: { title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const { t } = useI18n(); const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', h); ref.current?.focus();
    return () => window.removeEventListener('keydown', h);
  }, [onClose]);
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className={'drawer' + (wide ? ' drawer-wide' : '')} role="dialog" aria-modal="true" tabIndex={-1} ref={ref}>
        <header className="drawer-head"><h3>{title}</h3><button className="btn btn-ghost" onClick={onClose}>{t('close')} ✕</button></header>
        <div className="drawer-body">{children}</div>
      </aside>
    </>
  );
}
export function Modal({ title, onClose, children, footer }: { title: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode }) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  }, [onClose]);
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <div className="modal" role="dialog" aria-modal="true">
        <header className="modal-head"><h3>{title}</h3></header>
        <div className="modal-body">{children}</div>
        {footer && <footer className="modal-foot">{footer}</footer>}
      </div>
    </>
  );
}

// ---------- misc ----------
export function Spinner({ label }: { label?: string }) { return <div className="spinner-row"><span className="spinner" />{label}</div>; }
export function Empty({ children }: { children: ReactNode }) { return <div className="empty">{children}</div>; }
export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return <label className="field"><span className="field-label">{label}</span>{children}{hint && <span className="field-hint">{hint}</span>}</label>;
}

/** Load-on-mount helper with unavailable (503) awareness. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const seq = useRef(0);
  const reload = useCallback(() => {
    const my = ++seq.current;
    setLoading(true); setError(null);
    fn().then(d => { if (my === seq.current) setData(d); })
      .catch(e => { if (my === seq.current) setError(e instanceof ApiError ? e : new ApiError(-1, String(e))); })
      .finally(() => { if (my === seq.current) setLoading(false); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { reload(); }, [reload]);
  return { data, error, loading, reload, setData };
}
export function ErrorBox({ error, onRetry }: { error: ApiError; onRetry?: () => void }) {
  const { t } = useI18n();
  const msg = error.status === 503 ? t('err_unavailable') : error.status === 0 ? t('err_network') : error.message;
  return (
    <div className={'errbox' + (error.status === 503 ? ' errbox-soft' : '')} role="alert">
      <strong>{error.status === 503 ? '⚙ ' : '⚠ '}{msg}</strong>
      {onRetry && <button className="btn btn-sm" onClick={onRetry}>{t('retry')}</button>}
    </div>
  );
}
