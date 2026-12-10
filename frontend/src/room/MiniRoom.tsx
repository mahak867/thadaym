import { useRef, useState } from 'react';
import { useI18n } from '../i18n';
import { useRoomEngine, useRoomFeed } from './useRoom';
import Feed from './Feed';

const KEY = 'thadayam.room.mini.collapsed';

/** Collapsible live mini-room shown beside the chat. Collapsed state is persisted. */
export default function MiniRoom() {
  const { t } = useI18n();
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(KEY) === '1');
  const toggle = () => setCollapsed(c => { localStorage.setItem(KEY, c ? '0' : '1'); return !c; });
  if (collapsed) {
    return <aside className="mini-room collapsed"><button className="mini-room-tab" onClick={toggle} aria-expanded={false} title={t('room_expand')}>◀ {t('tab_room')}</button></aside>;
  }
  return <MiniOpen onCollapse={toggle} />;
}

function MiniOpen({ onCollapse }: { onCollapse: () => void }) {
  const { t } = useI18n();
  const ref = useRef<HTMLCanvasElement>(null);
  useRoomEngine(ref, true);
  const feed = useRoomFeed(6);
  return (
    <aside className="mini-room" aria-label={t('tab_room')}>
      <div className="mini-room-head"><b>{t('tab_room')}</b><span className="spacer" />
        <button className="icon-btn" onClick={onCollapse} aria-expanded={true} title={t('room_collapse')} aria-label={t('room_collapse')}>▶</button></div>
      <canvas ref={ref} className="mini-room-canvas" role="img" aria-label={t('room_canvas_label')} />
      <div className="mini-room-sub muted small">{t('room_feed')}</div>
      <Feed items={feed} className="mini" />
    </aside>
  );
}
