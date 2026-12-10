import { useI18n } from '../i18n';
import { describeEvent, type StampedEvent } from './events';

const COLOR: Record<string, string> = { verify: '#4ade80', answer: '#4ade80', audit_verify: '#4ade80', refusal: '#fbbf24', error: '#f87171', question: '#93c5fd', document: '#d8c288', scan: '#d4b86a', parse: '#97c459', legal: '#e0a3b8', tool: '#7fd4ff' };
const hm = (ts: number) => new Date(ts).toLocaleTimeString('en-GB');

export default function Feed({ items, className }: { items: StampedEvent[]; className?: string }) {
  const { lang, t } = useI18n();
  return (
    <ol className={'room-feed ' + (className || '')} aria-label={t('room_feed')} aria-live="polite">
      {items.length === 0 && <li className="room-feed-empty">{t('room_feed_empty')}</li>}
      {items.map(s => (
        <li key={s.id}><i style={{ background: COLOR[s.ev.type] || '#9ba1c6' }} /><time>{hm(s.ts)}</time><span>{describeEvent(s.ev, lang)}</span></li>
      ))}
    </ol>
  );
}
