export interface SubtitleStyle {
  font: string | null;
  size: number;
  color: string;
  highlight: string;
  stroke_color: string;
  stroke: number;
  position: number;
  max_words: number;
  uppercase: boolean;
  animate: boolean;
  pop_scale: number;
  pop_ms: number;
  shadow: boolean;
  pill: boolean;
}

export interface VideoGrade {
  preset: string;
  brightness: number;
  contrast: number;
  saturation: number;
  gamma: number;
  sharpness: number;
  warmth: number;
  denoise: boolean;
  protect_highlights: boolean;
}

export interface Settings {
  backend: string;
  gemini_api_key: string | null;
  gemini_model: string;
  openai_base_url: string;
  openai_model: string;
  openai_api_key: string;
  openai_cloud_api_key: string | null;
  openai_cloud_model: string;
  anthropic_api_key: string | null;
  anthropic_model: string;
  chunk_chars: number | null;
  temperature: number;
  use_whisper_api: boolean;
  whisper_api_url: string;
  whisper_engine: string;
  whisper_model: string;
  language: string | null;
  cache_dir: string;
  use_cache: boolean;
  /** Only clips graded at least this (0 to 10) are suggested. */
  min_score: number;
  min_seconds: number;
  max_seconds: number;
  width: number;
  height: number;
  crop: string;
  subtitles: SubtitleStyle;
  snap_words: boolean;
  pad_start: number;
  pad_end: number;
  audio_fade_in: number;
  audio_fade_out: number;
  video_fade_out: number;
  dynamic_zoom: boolean;
  progress_bar: boolean;
  /** Seconds: silences from this length on are removed, leaving this much air. */
  pause_min: number;
  pause_keep: number;
  render_engine: string;
  video_encoder: string;
  grade: VideoGrade;
  target_language: string;
  tts_backend: string;
  tts_base_url: string;
  tts_model: string;
  tts_api_key: string;
  tts_voice: string;
  gemini_tts_model: string;
  gemini_tts_voice: string;
}

export interface ClipItem {
  id: string;
  selected: boolean;
  /** The user chose these times: the engine must not move them. */
  exact: boolean;
  /** Title, times or texts changed by hand: survives a new analysis. */
  edited: boolean;
  /** Path of the last video rendered from this clip. */
  rendered: string;
  start: number;
  end: number;
  title: string;
  reason: string;
  score: number;
  /** Grade from 0 to 10 for each criterion; empty for manual clips. */
  criteria: Record<string, number>;
  description: string;
  hashtags: string[];
}

export interface TranscriptSegment {
  index: number;
  start: number;
  end: number;
  text: string;
  /** As it was when the project was opened. */
  originalText: string;
  /** What the engine has stored. */
  savedText: string;
}

export interface ProgressEvent {
  stage: string;
  percent: number;
  detail: string;
  indeterminate: boolean;
}

export interface LogEntry {
  level: string;
  message: string;
  time: string;
}

export interface AppInfo {
  version: string;
  projectRoot: string;
  pythonPath: string;
  encoder: string;
  ffmpeg: boolean;
  ready: boolean;
  optional?: Record<string, boolean>;
}

export function defaultSettings(): Settings {
  return {
    backend: 'gemini',
    gemini_api_key: '',
    gemini_model: 'gemini-2.5-flash',
    openai_base_url: 'http://localhost:11434/v1',
    openai_model: 'qwen3:30b',
    openai_api_key: 'none',
    openai_cloud_api_key: '',
    openai_cloud_model: 'gpt-6.2-sol',
    anthropic_api_key: '',
    anthropic_model: 'claude-opus-5-6',
    chunk_chars: null,
    temperature: 0.7,
    use_whisper_api: false,
    whisper_api_url: 'http://localhost:9191/inference',
    whisper_engine: 'faster-whisper',
    whisper_model: 'base',
    language: 'pt',
    cache_dir: '',
    use_cache: true,
    min_score: 8.5,
    min_seconds: 30,
    max_seconds: 60,
    width: 1080,
    height: 1920,
    crop: 'auto',
    subtitles: {
      font: null,
      size: 0.06,
      color: '#FFFFFF',
      highlight: '#FFD400',
      stroke_color: '#000000',
      stroke: 0.12,
      position: 0.68,
      max_words: 3,
      uppercase: true,
      animate: true,
      pop_scale: 1.12,
      pop_ms: 130,
      shadow: true,
      pill: false,
    },
    snap_words: true,
    pad_start: 0.15,
    pad_end: 0.45,
    audio_fade_in: 0.08,
    audio_fade_out: 0.45,
    video_fade_out: 0.35,
    dynamic_zoom: true,
    progress_bar: false,
    pause_min: 0.6,
    pause_keep: 0.25,
    render_engine: 'ffmpeg',
    video_encoder: 'auto',
    grade: {
      preset: 'clean',
      brightness: 0.0,
      contrast: 1.05,
      saturation: 0.96,
      gamma: 1.04,
      sharpness: 0.45,
      warmth: 0.0,
      denoise: true,
      protect_highlights: true,
    },
    target_language: 'pt-BR',
    tts_backend: 'gemini',
    tts_base_url: 'http://127.0.0.1:8085/v1',
    tts_model: '',
    tts_api_key: 'none',
    tts_voice: '',
    gemini_tts_model: 'gemini-3.8-flash-tts',
    gemini_tts_voice: 'Charon',
  };
}

export const VIDEO_LANGUAGES: { code: string; label: string }[] = [
  { code: '', label: 'Automático' },
  { code: 'pt', label: 'Português' },
  { code: 'en', label: 'Inglês' },
  { code: 'es', label: 'Espanhol' },
  { code: 'fr', label: 'Francês' },
  { code: 'it', label: 'Italiano' },
  { code: 'de', label: 'Alemão' },
];

/** Empty or whitespace counts as automatic detection (null). */
export function normalizeVideoLanguage(value: string | null | undefined): string | null {
  const code = (value ?? '').trim();
  return code || null;
}

/** Keeps an unknown stored language code as one extra option so it isn't silently lost. */
export function videoLanguageOptions(current: string | null | undefined): { code: string; label: string }[] {
  const code = normalizeVideoLanguage(current);
  if (!code || VIDEO_LANGUAGES.some((l) => l.code === code)) return VIDEO_LANGUAGES;
  return [...VIDEO_LANGUAGES, { code, label: code }];
}

export const TARGET_LANGUAGES: { code: string; label: string }[] = [
  { code: 'pt-BR', label: 'Português (BR)' },
  { code: 'es', label: 'Espanhol' },
  { code: 'en', label: 'Inglês' },
  { code: 'fr', label: 'Francês' },
  { code: 'it', label: 'Italiano' },
  { code: 'de', label: 'Alemão' },
];

export const CRITERIA: { key: string; label: string; help: string }[] = [
  { key: 'hook', label: 'Gancho', help: 'O começo prende a atenção' },
  { key: 'complete', label: 'Sentido completo', help: 'Tem começo, meio e fim sem depender do resto' },
  { key: 'message', label: 'Mensagem', help: 'Transmite uma verdade bíblica clara e fiel' },
  { key: 'impact', label: 'Impacto', help: 'Toca, confronta, consola ou ajuda quem ouve' },
  { key: 'clarity', label: 'Clareza', help: 'A fala é direta, sem rodeios' },
];

export function newId(): string {
  return crypto.randomUUID().replace(/-/g, '').slice(0, 10);
}

export function toClipItem(c: Partial<ClipItem>): ClipItem {
  return {
    id: String(c.id || newId()),
    selected: c.selected !== false,
    exact: Boolean(c.exact),
    edited: Boolean(c.edited),
    rendered: String(c.rendered || ''),
    start: Number(c.start || 0),
    end: Number(c.end || 0),
    title: String(c.title || ''),
    reason: String(c.reason || ''),
    score: Number(c.score || 0),
    criteria: c.criteria || {},
    description: String(c.description || ''),
    hashtags: Array.isArray(c.hashtags) ? c.hashtags.map(String) : [],
  };
}
