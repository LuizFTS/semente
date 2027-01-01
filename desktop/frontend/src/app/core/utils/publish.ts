export interface PublishPost {
  id: string;
  file: string;
  available: boolean;
  title: string;
  description: string;
  hashtags: string[];
  channel: string;
  /** Local date and time, "2027-01-20T18:00", or empty. */
  when: string;
  dubbed: boolean | null;
  /** Declared as made or altered by AI. Null = still to be decided. */
  synthetic: boolean | null;
  paid: boolean;
  kids: boolean;
  state: 'draft' | 'waiting' | 'sending' | 'sent' | 'error' | 'unsure';
  percent: number;
  message: string;
  video: string;
  archive: string;
  archive_error: string;
}

export interface PublishState {
  posts: PublishPost[];
  channels: { id: string; title: string }[];
  archive_root: string;
  drive: string;
  paused: string;
  connecting: boolean;
  login_error: string;
}

export const TITLE_LIMIT = 100;
export const DESCRIPTION_LIMIT = 5000;
const MARGIN = 5 * 60_000;
const MAX_DAYS = 730;

const two = (n: number): string => String(n).padStart(2, '0');

export function localDay(d: Date): string {
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
}

/** "18h", "18:30", "9" and "0930" become "18:00", "18:30", "09:00" and "09:30". Repeated ones go away. */
export function parseTimes(text: string): string[] {
  const out = new Set<string>();
  for (const part of text.split(/[\s,;]+/).filter(Boolean)) {
    const found = /^(\d{1,2})(?:[:h]?(\d{2})|h)?$/i.exec(part);
    const [hour, minute] = [Number(found?.[1]), Number(found?.[2] ?? 0)];
    if (!found || hour > 23 || minute > 59) throw new Error(`Horário inválido: ${part}`);
    out.add(`${two(hour)}:${two(minute)}`);
  }
  return [...out].sort();
}

/** Next free slots from `start` on, in the chosen weekdays (0 = Sunday) and times. */
export function distribute(rule: {
  start: string;
  weekdays: ReadonlySet<number>;
  times: string[];
  count: number;
  taken: ReadonlySet<string>;
  now: Date;
}): string[] {
  const out: string[] = [];
  const [year, month, day] = rule.start.split('-').map(Number);
  if (!year || !rule.weekdays.size || !rule.times.length) return out;
  for (let i = 0; i < MAX_DAYS && out.length < rule.count; i++) {
    const date = new Date(year, month - 1, day + i);
    if (!rule.weekdays.has(date.getDay())) continue;
    for (const time of rule.times) {
      const slot = `${localDay(date)}T${time}`;
      if (out.length < rule.count && !rule.taken.has(slot) && !isLate(slot, rule.now)) out.push(slot);
    }
  }
  return out;
}

export function isLate(when: string, now: Date): boolean {
  return new Date(when).getTime() < now.getTime() + MARGIN;
}

export function isEditable(p: PublishPost): boolean {
  return p.state === 'draft' || p.state === 'error' || p.state === 'unsure';
}

/** What is missing before it can be sent. The engine checks the same again. */
export function problems(p: PublishPost, channels: PublishState['channels'], now: Date): string[] {
  const out: string[] = [];
  if (!p.available) out.push('O vídeo não está mais no computador');
  if (!p.title) out.push('Falta o título');
  else if (p.title.length > TITLE_LIMIT) out.push(`Título com mais de ${TITLE_LIMIT} caracteres`);
  if (p.description.length > DESCRIPTION_LIMIT) out.push(`Descrição com mais de ${DESCRIPTION_LIMIT} caracteres`);
  if (/[<>]/.test(p.title + p.description)) out.push('O YouTube não aceita < e >');
  if (!channels.some((c) => c.id === p.channel)) out.push(channels.length ? 'Escolha o canal' : 'Conecte um canal');
  if (!p.when) out.push('Defina a data');
  else if (isLate(p.when, now)) out.push('A data já passou ou está próxima demais');
  if (p.synthetic === null) out.push('Diga se há conteúdo gerado por IA');
  return out;
}

/** Another video of the same channel at the same time. Allowed, but rarely wanted. */
export function clashes(p: PublishPost, posts: PublishPost[]): boolean {
  return !!p.when && posts.some((o) => o.id !== p.id && o.channel === p.channel && o.when === p.when);
}

export function showWhen(when: string): string {
  if (!when) return 'Sem data';
  return new Date(when).toLocaleString('pt-BR', {
    weekday: 'short', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit',
  });
}
