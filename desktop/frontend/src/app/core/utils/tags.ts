/** Size of the tags field on YouTube. */
const LIMIT = 500;

export function joinTags(tags: string[]): string {
  return tags.join(', ');
}

export function parseTags(text: string): string[] {
  return text
    .split(/[\s,]+/)
    .filter(Boolean)
    .map((t) => (t.startsWith('#') ? t : `#${t}`));
}

export function tagsNote(tags: string[]): string {
  const size = joinTags(tags).length;
  return `${size} de ${LIMIT} caracteres${size > LIMIT ? '. O YouTube aceita até 500' : ''}`;
}
