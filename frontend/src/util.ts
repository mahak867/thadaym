export function inr(n: number | string): string {
  const v = Number(n);
  if (!isFinite(v)) return String(n);
  return '₹' + v.toLocaleString('en-IN', { maximumFractionDigits: 2 });
}
export function shortHash(h?: string | null): string { return h ? h.slice(0, 8) + '…' + h.slice(-6) : '—'; }
export function fmtBytes(n: number): string {
  if (n < 1024) return n + ' B';
  if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
  return (n / 1048576).toFixed(1) + ' MB';
}
export function fmtDT(s?: string | null): string {
  if (!s) return '—';
  const d = new Date(s);
  if (isNaN(d.getTime())) return s;
  const p = (x: number) => String(x).padStart(2, '0');
  return `${p(d.getDate())}-${p(d.getMonth() + 1)}-${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
export function pct(x: number | undefined | null, digits = 1): string {
  if (x == null || !isFinite(x)) return '—';
  const v = x <= 1 ? x * 100 : x;
  return v.toFixed(digits).replace(/\.0$/, '') + '%';
}
export function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
export function citeKey(c: { table: string; row_id: number }) { return `${c.table}:${c.row_id}`; }
