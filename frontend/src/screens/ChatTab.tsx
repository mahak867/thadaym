import { Fragment, useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { api } from '../api';
import { useI18n } from '../i18n';
import { Chip, ErrorBox, Spinner, useLoad, useToast } from '../components/ui';
import type { CaseCtx } from './Workspace';
import type { ChatMessage, Citation } from '../types';
import MiniRoom from '../room/MiniRoom';
import { detectLang, emitChatResponse, emitRoom } from '../room/events';

const PROMPTS = [
  'இந்த எண்ணின் முக்கிய தொடர்புகள் யார்?',
  'Who did the suspect call between 2 am and 4 am?',
  'பாதிக்கப்பட்டவரின் பணம் எங்கு சென்றது?',
  'Where did the victim\'s money go?',
  'What should I do next?',
  'Generate notice to Airtel',
];

function renderContent(text: string, cites: Citation[], open: (c: Citation) => void): ReactNode[] {
  const parts = text.split(/(\[\d+\])/g);
  return parts.map((p, i) => {
    const m = /^\[(\d+)\]$/.exec(p);
    if (m) {
      const n = Number(m[1]); const c = cites[n - 1];
      if (c) return <button key={i} className="cite" onClick={() => open(c)} title={`${c.file} · ${c.table} #${c.row_id}`} aria-label={`Source ${n}`}>{n}</button>;
    }
    return <Fragment key={i}>{p}</Fragment>;
  });
}

function Bubble({ m, open }: { m: ChatMessage; open: (c: Citation) => void }) {
  const { t } = useI18n();
  if (m.role === 'user') return <div className="msg msg-user">{m.content}</div>;
  const v = m.verification; const failed = v ? (v.failed?.length ?? 0) > 0 || v.passed < v.checked : false;
  const cites = m.citations || [];
  const mn = m.model?.name || m.model_name; const mv = m.model?.version || m.model_version;
  const lk = m.lang === 'ta' ? 'lang_ta' : m.lang === 'en' ? 'lang_en' : 'lang_mixed';
  return (
    <div className="msg msg-assistant">
      {renderContent(m.content, cites, open)}
      <div className="msg-foot">
        {v && (failed
          ? <Chip tone="bad">✗ {t('verify_failed')} {v.passed}/{v.checked}</Chip>
          : <Chip tone="ok">✓ {t('verified')} {v.passed}/{v.checked}</Chip>)}
        {cites.length > 0 && <Chip tone="warn">{t('indicator_verify')}</Chip>}
        {m.lang && <Chip>{t(lk)}</Chip>}
        {mn && <span>{t('model_label')}: {mn}{mv ? ' ' + mv : ''}</span>}
      </div>
    </div>
  );
}

export default function ChatTab({ caseId, openSource }: CaseCtx) {
  const { t } = useI18n(); const toast = useToast();
  const { data, error, loading, reload } = useLoad(() => api.get<ChatMessage[]>(`/cases/${caseId}/chat`), [caseId]);
  const [msgs, setMsgs] = useState<ChatMessage[]>([]);
  const [text, setText] = useState(''); const [busy, setBusy] = useState(false); const [secs, setSecs] = useState(0);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { if (data) setMsgs(data.filter(m => m.role !== 'summary')); }, [data]);
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }); }, [msgs, busy]);
  useEffect(() => {
    if (!busy) return; setSecs(0);
    const s = Date.now(); const iv = setInterval(() => setSecs(Math.floor((Date.now() - s) / 1000)), 500);
    return () => clearInterval(iv);
  }, [busy]);

  const send = async (q: string) => {
    q = q.trim(); if (!q || busy) return;
    setMsgs(a => [...a, { id: 'u' + Date.now(), role: 'user', content: q }]); setText(''); setBusy(true);
    emitRoom({ type: 'question', text: q, lang: detectLang(q) });
    try {
      const r = await api.post<ChatMessage>(`/cases/${caseId}/chat`, { question: q });
      setMsgs(a => [...a, { ...r, role: 'assistant' }]);
      emitChatResponse(r);
    } catch (e) { emitRoom({ type: 'error', message: e instanceof Error ? e.message : String(e) }); toast.error(e); setMsgs(a => [...a, { id: 'e' + Date.now(), role: 'assistant', content: '⚠ ' + t('chat_error') }]); }
    finally { setBusy(false); }
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(text); } };

  return (
    <div className="chat-layout"><div className="chat-col">
      {error && <ErrorBox error={error} onRetry={reload} />}
      <div className="msgs" aria-live="polite">
        {loading && !data && <Spinner label={t('loading')} />}
        {data && msgs.length === 0 && <div className="empty">{t('chat_empty')}</div>}
        {msgs.map(m => <Bubble key={m.id} m={m} open={openSource} />)}
        {busy && <div className="msg msg-assistant"><span className="spinner-row" style={{ padding: 0 }}><span className="spinner" />{t('thinking')} {secs}{t('elapsed_s')}</span></div>}
        <div ref={end} />
      </div>
      <div className="muted small">{t('suggested_prompts')}</div>
      <div className="prompts">{PROMPTS.map(p => <button key={p} className="prompt-chip" onClick={() => send(p)} disabled={busy}>{p}</button>)}</div>
      <div className="composer">
        <textarea rows={2} value={text} placeholder={t('chat_placeholder')} onChange={e => setText(e.target.value)} onKeyDown={onKey} aria-label={t('tab_chat')} />
        <button className="btn btn-primary" style={{ height: 48 }} onClick={() => send(text)} disabled={busy || !text.trim()}>{t('send')} ➤</button>
      </div>
    </div><MiniRoom /></div>
  );
}
