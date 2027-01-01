import type { ProjectSummary } from '../models/plan.models';

const STOPPED: Record<string, string> = {
  download: 'parou ao obter o vídeo',
  transcribe: 'parou ao transcrever',
  clips: 'parou ao escolher os trechos',
};

export function formatSize(bytes: number): string {
  if (!bytes) return '';
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1).replace('.', ',')} GB`;
  return `${Math.max(1, Math.round(bytes / 1e6))} MB`;
}

/** An analysis that was cancelled, failed or was interrupted. */
export function isUnfinished(p: ProjectSummary): boolean {
  return p.stage !== 'ready';
}

export function projectNote(p: ProjectSummary, queued = false): string {
  const size = formatSize(p.size);
  if (queued) return size || 'aguardando o vídeo';
  if (isUnfinished(p)) return [STOPPED[p.stage] ?? 'não terminou', size].filter(Boolean).join(' · ');
  return [
    `${p.clips} corte(s)`,
    p.rendered ? `${p.rendered} renderizado(s)` : '',
    p.available ? size : 'o vídeo não está mais no computador',
  ]
    .filter(Boolean)
    .join(' · ');
}

export function exportName(title: string): string {
  const name = title
    .replace(/[^\p{L}\p{N} ._-]+/gu, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 80);
  return `${name || 'projeto'}.semente`;
}
