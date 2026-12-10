import { useEffect, useRef, useState, type RefObject } from 'react';
import { OfficeEngine } from './engine';
import { roomBus, type StampedEvent } from './events';
import { useI18n } from '../i18n';

import '@fontsource/pixelify-sans/latin-400.css';
import '@fontsource/pixelify-sans/latin-600.css';
import '@fontsource/ibm-plex-mono/latin-400.css';
import '@fontsource/ibm-plex-mono/latin-500.css';
import '@fontsource/noto-sans-tamil/tamil-400.css';
import '@fontsource/noto-sans-tamil/tamil-600.css';
import '@fontsource/noto-sans-tamil/latin-400.css';
import '@fontsource/noto-sans-tamil/latin-600.css';

export const prefersReducedMotion = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;

/** Owns one OfficeEngine for a canvas: feeds it bus events, follows the language toggle, and stops rendering when off-screen. */
export function useRoomEngine(ref: RefObject<HTMLCanvasElement>, mini: boolean, paused = false) {
  const { lang } = useI18n();
  const eng = useRef<OfficeEngine | null>(null);
  const langRef = useRef(lang); langRef.current = lang;
  useEffect(() => {
    const cv = ref.current; if (!cv) return;
    const e = new OfficeEngine(cv, { mini, lang: langRef.current, reducedMotion: prefersReducedMotion() });
    eng.current = e;
    e.start();
    // catch a freshly mounted room up with what really just happened (last 15 s only)
    for (const s of roomBus.recent(15000)) e.dispatch(s.ev);
    const off = roomBus.subscribe(s => e.dispatch(s.ev));
    const io = typeof IntersectionObserver === 'function' ? new IntersectionObserver(en => { for (const x of en) e.setVisible(x.isIntersecting); }, { threshold: 0.05 }) : null;
    io?.observe(cv);
    const mq = typeof matchMedia === 'function' ? matchMedia('(prefers-reduced-motion: reduce)') : null;
    const onMq = () => e.setReducedMotion(!!mq?.matches);
    mq?.addEventListener?.('change', onMq);
    return () => { off(); io?.disconnect(); mq?.removeEventListener?.('change', onMq); e.destroy(); eng.current = null; };
  }, [ref, mini]);
  useEffect(() => { eng.current?.setLang(lang); }, [lang]);
  useEffect(() => { eng.current?.setPaused(paused); }, [paused]);
  return eng;
}

/** Last N real events, newest first. */
export function useRoomFeed(max = 8): StampedEvent[] {
  const [items, setItems] = useState<StampedEvent[]>(() => roomBus.history().slice(-max).reverse());
  useEffect(() => {
    setItems(roomBus.history().slice(-max).reverse());
    return roomBus.subscribe(s => setItems(a => [s, ...a].slice(0, max)));
  }, [max]);
  return items;
}
