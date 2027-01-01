import type { Settings } from '../models/studio.models';

/** The three ways to choose clips. Providers reached with an API key share the external one. */
export type AiMode = 'local' | 'external' | 'none';

export const AI_MODES: { id: AiMode; label: string }[] = [
  { id: 'local', label: 'IA local' },
  { id: 'external', label: 'IA externa (via API)' },
  { id: 'none', label: 'Sem IA' },
];

type TextField = 'gemini_api_key' | 'gemini_model' | 'openai_cloud_api_key' | 'openai_cloud_model' | 'anthropic_api_key' | 'anthropic_model';

export interface AiProvider {
  id: string;
  label: string;
  key: TextField;
  model: TextField;
}

export const AI_PROVIDERS: AiProvider[] = [
  { id: 'gemini', label: 'Google Gemini', key: 'gemini_api_key', model: 'gemini_model' },
  { id: 'openai-cloud', label: 'OpenAI', key: 'openai_cloud_api_key', model: 'openai_cloud_model' },
  { id: 'anthropic', label: 'Anthropic', key: 'anthropic_api_key', model: 'anthropic_model' },
];

export function aiMode(backend: string): AiMode {
  if (backend === 'none') return 'none';
  return AI_PROVIDERS.some((p) => p.id === backend) ? 'external' : 'local';
}

/** What to use when an option is chosen. `last` is the external provider used before, if any. */
export function backendForMode(mode: AiMode, settings: Settings, last?: string): string {
  if (mode === 'none') return 'none';
  if (mode === 'local') return 'openai';
  if (aiMode(settings.backend) === 'external') return settings.backend;
  return last ?? AI_PROVIDERS.find((p) => (settings[p.key] || '').trim())?.id ?? 'gemini';
}
