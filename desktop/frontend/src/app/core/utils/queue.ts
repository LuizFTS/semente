import type { QueueItem } from '../models/plan.models';

const WAITING: Partial<Record<QueueItem['state'], string>> = {
  waiting: 'Na fila para obter o vídeo',
  fetched: 'Vídeo pronto. Aguardando a vez de transcrever',
};

/** Still to be finished, unlike one that failed and waits for a decision. */
export function isActive(item: QueueItem): boolean {
  return item.state !== 'error';
}

/** The one worth following: the transcription, or the download while there is none. */
export function currentItem(queue: QueueItem[]): QueueItem | null {
  return queue.find((i) => i.state === 'analyzing') ?? queue.find((i) => i.state === 'fetching') ?? null;
}

export function queueNote(item: QueueItem): string {
  if (item.state === 'error') return item.message;
  return WAITING[item.state] ?? [item.status, item.detail].filter(Boolean).join(' · ');
}

/**
 * Whether to show a finished analysis right away. Never in the middle of something: another project
 * being edited, a render, or an address being typed for the next one.
 */
export function opensByItself(now: {
  busy: boolean;
  typing: boolean;
  editing: boolean;
  atSource: boolean;
  othersInQueue: boolean;
}): boolean {
  if (now.busy || now.typing) return false;
  return !now.editing || (now.atSource && !now.othersInQueue);
}
