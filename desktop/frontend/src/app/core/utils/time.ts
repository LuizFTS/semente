export function formatTime(sec: number): string {
  const total = Math.max(0, Math.round(sec || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return [h, m, s].map((v) => String(v).padStart(2, '0')).join(':');
}

export function parseTime(value: string): number {
  const text = (value || '').trim().replace(',', '.');
  const parts = text.split(':').map((p) => Number(p));
  if (parts.some((n) => Number.isNaN(n) || n < 0)) {
    throw new Error(`Tempo inválido: ${value}`);
  }
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  if (parts.length === 1) return parts[0];
  throw new Error(`Tempo inválido: ${value}`);
}
