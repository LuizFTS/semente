import type { SubtitleStyle, VideoGrade } from './studio.models';

/** Every time in a plan is in seconds of the source video. */
export interface Cut {
  start: number;
  end: number;
}

export interface Keyframe {
  t: number;
  /** Center of the crop window, as a fraction of the source frame. */
  x: number;
  y: number;
  origin: 'auto' | 'manual';
}

export interface Framing {
  mode: 'follow' | 'fixed';
  x: number;
  y: number;
  zoom: number;
  /** null = follow the global setting. */
  dynamic_zoom: boolean | null;
  keyframes: Keyframe[];
}

export interface CaptionWord {
  t0: number;
  t1: number;
  text: string;
}

export interface CaptionBlock {
  id: string;
  words: CaptionWord[];
  hidden: boolean;
}

export interface Sentence {
  id: string;
  start: number;
  end: number;
  source: string;
  text: string;
  translated_from: string;
  edited: boolean;
  shortened: number;
  audio: string;
  /** Natural length in seconds. */
  duration: number;
  /** Relative to the start of the audio. */
  words: CaptionWord[];
  /** Where the original words are: differs from start/end when the user moved the sentence. */
  spoken_start?: number;
  spoken_end?: number;
}

/** The user split or joined sentences at this moment of the video (start of the second one). */
export interface SentenceBreak {
  at: number;
  split: boolean;
}

/** The user moved the sentence whose original words begin at `at`. */
export interface SentenceTiming {
  at: number;
  start: number;
  end: number;
}

export interface Translation {
  language: string;
  captions: boolean;
  audio: boolean;
  engine: string;
  voice: string;
  /** null = muted. */
  original_db: number | null;
  sentences: Sentence[];
  /** Missing in projects saved before it existed. The last one at a place wins. */
  breaks?: SentenceBreak[];
  timings?: SentenceTiming[];
  title: string;
  description: string;
  hashtags: string[];
}

export interface PlanWarning {
  type: string;
  start: number;
  end: number;
  message: string;
}

export interface EditPlan {
  version: number;
  clip_id: string;
  cuts: Cut[];
  framing: Framing;
  captions: CaptionBlock[];
  captions_on: boolean;
  captions_max_words: number;
  captions_edited: boolean;
  /** null = follow the global style. */
  style: SubtitleStyle | null;
  grade: VideoGrade | null;
  volume_db: number;
  normalize_audio: boolean;
  warnings: PlanWarning[];
  auto_start: number;
  auto_end: number;
  edited: boolean;
  translation?: Translation | null;
}

export interface VideoInfo {
  width: number;
  height: number;
  duration: number;
  fps: number;
  has_audio: boolean;
}

export interface ProjectSummary {
  id: string;
  title: string;
  original: string;
  duration: number;
  updated: number;
  clips: number;
  rendered: number;
  available: boolean;
  size: number;
}
