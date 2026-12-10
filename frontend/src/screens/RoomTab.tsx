import { useRef, useState } from 'react';
import { useI18n } from '../i18n';
import { useRoomEngine, useRoomFeed } from '../room/useRoom';
import Feed from '../room/Feed';
import type { CaseCtx } from './Workspace';

export default function RoomTab(_: CaseCtx) {
  const { t } = useI18n();
  const ref = useRef<HTMLCanvasElement>(null);
  const [paused, setPaused] = useState(false);
  const eng = useRoomEngine(ref, false, paused);
  const feed = useRoomFeed(5);
  return (
    <div className="room-page">
      <div className="room-stage">
        <canvas ref={ref} className="room-canvas" role="img" aria-label={t('room_canvas_label')} />
        <div className="room-feed-box" title={t('room_note')}>
          <div className="room-feed-title">{t('room_feed')}</div>
          <Feed items={feed} className="overlay" />
        </div>
        <div className="room-ctl" role="group" aria-label={t('room_controls')}>
          <button onClick={() => eng.current?.zoomIn()} aria-label={t('room_zoom_in')} title={t('room_zoom_in')}>+</button>
          <button onClick={() => eng.current?.zoomOut()} aria-label={t('room_zoom_out')} title={t('room_zoom_out')}>−</button>
          <button onClick={() => eng.current?.resetView()} aria-label={t('room_reset')} title={t('room_reset')}>⟲</button>
          <button onClick={() => setPaused(p => !p)} aria-pressed={paused} aria-label={paused ? t('room_resume') : t('room_pause')} title={paused ? t('room_resume') : t('room_pause')}>{paused ? '▶' : '⏸'}</button>
        </div>
      </div>
    </div>
  );
}
