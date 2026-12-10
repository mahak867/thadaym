import { api, ApiError } from '../api';
import { useI18n } from '../i18n';
import { Chip, ErrorBox, HashCell, Spinner, useLoad } from '../components/ui';
import type { EvalResult, ModelInfo } from '../types';
import { pct } from '../util';

function Tile({ v, l, s, tone }: { v: string; l: string; s?: string; tone?: 'good' | 'accent' }) {
  return <div className={'card tile ' + (tone || '')}><div className="v">{v}</div><div className="l">{l}</div>{s && <div className="s">{s}</div>}</div>;
}

export default function System() {
  const { t } = useI18n();
  const model = useLoad(() => api.get<ModelInfo>('/system/model'), []);
  const ev = useLoad(() => api.get<EvalResult>('/system/eval'), []);
  const evMissing = ev.error instanceof ApiError && ev.error.status === 404;
  const e = ev.data;
  const langVal = (k: string): { acc?: number; n?: number } | null => {
    const x = e?.by_lang?.[k]; if (x == null) return null;
    return typeof x === 'number' ? { acc: x } : { acc: x.accuracy, n: x.n };
  };
  const m = model.data;
  return (
    <div className="page">
      <div className="page-head"><h2>{t('system_title')}</h2></div>
      <div className="card card-pad" style={{ marginBottom: 18 }}>
        <h3>{t('model_info')}</h3>
        {model.error && <ErrorBox error={model.error} onRetry={model.reload} />}
        {model.loading && !m && <Spinner label={t('loading')} />}
        {m && <dl className="kv" style={{ gridTemplateColumns: 'max-content max-content max-content max-content', gap: '8px 28px' }}>
          <dt>{t('model_name')}</dt><dd><b>{m.name}</b></dd>
          <dt>{t('model_version')}</dt><dd>{m.version}</dd>
          <dt>{t('backend')}</dt><dd><code>{m.backend}</code></dd>
          <dt>{t('available')}</dt><dd><Chip tone={m.available ? 'ok' : 'bad'}>{m.available ? '✓ ' + t('available') : '✗ ' + t('unavailable')}</Chip></dd>
          <dt>SHA-256</dt><dd><HashCell hash={m.sha256} /></dd>
        </dl>}
      </div>
      <h3 style={{ marginBottom: 10, fontSize: 18 }}>{t('eval_title')}</h3>
      {ev.loading && !e && <Spinner label={t('loading')} />}
      {evMissing && <div className="card empty" style={{ fontSize: 17 }}>{t('eval_none')}</div>}
      {ev.error && !evMissing && <ErrorBox error={ev.error} onRetry={ev.reload} />}
      {e && (
        <>
          <div className="tiles">
            <Tile tone="good" v={pct(e.accuracy)} l={t('eval_accuracy')} s={t('higher_better')} />
            <Tile tone="good" v={pct(e.refusal_correct)} l={t('eval_refusal')} s={t('higher_better')} />
            <Tile tone="accent" v={pct(e.fabrication_rate)} l={t('eval_fab')} s={t('lower_better')} />
            <Tile v={e.p50_ms >= 1000 ? (e.p50_ms / 1000).toFixed(1) + ' s' : Math.round(e.p50_ms) + ' ms'} l={t('eval_p50')} />
            <Tile v={String(e.n)} l={t('eval_n')} />
          </div>
          <h3 style={{ margin: '20px 0 10px' }}>{t('eval_by_lang')}</h3>
          <div className="tiles">
            {(['ta', 'en', 'mixed'] as const).map(k => { const x = langVal(k); return x ? <Tile key={k} v={pct(x.acc)} l={t(k === 'ta' ? 'lang_ta' : k === 'en' ? 'lang_en' : 'lang_mixed')} s={x.n != null ? `n = ${x.n}` : t('eval_accuracy')} /> : null; })}
          </div>
          <p className="muted small" style={{ marginTop: 14 }}>{t('eval_note')}</p>
        </>)}
    </div>
  );
}
