import type { Settings } from '../models/studio.models';

export interface VoiceOption {
  id: string;
  label: string;
}

/** Builds the select options, keeping a stored voice even when the server doesn't list it. */
export function buildVoiceOptions(
  voices: VoiceOption[],
  stored: string,
  emptyLabel?: string
): VoiceOption[] {
  const options: VoiceOption[] = [];
  if (emptyLabel !== undefined) {
    options.push({ id: '', label: emptyLabel });
  }
  if (stored && !voices.some((v) => v.id === stored)) {
    options.push({ id: stored, label: stored });
  }
  options.push(...voices);
  return options;
}

/** Falls back to a text field when the voice list failed to load or came back empty. */
export function shouldUseVoiceInput(
  loading: boolean,
  loaded: boolean,
  error: string,
  voices: VoiceOption[]
): boolean {
  return !loading && (Boolean(error) || (loaded && voices.length === 0));
}

export function voiceForEngine(
  settings: Pick<Settings, 'gemini_tts_voice' | 'tts_voice'>,
  engine: string
): string {
  return engine === 'gemini' ? settings.gemini_tts_voice : settings.tts_voice;
}

/** Local server voices belong to a single language. */
export function shouldClearVoiceOnLanguageChange(engine: string): boolean {
  return engine === 'server';
}

export function voiceSampleUrl(mediaBaseUrl: string, file: string): string {
  const base = mediaBaseUrl.replace(/\/+$/, '');
  return `${base}/cache/${file}`;
}
