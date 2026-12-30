import type { VideoGrade } from './studio.models';

type GradeValues = Omit<VideoGrade, 'preset'>;

export const GRADE_PRESETS: { id: string; label: string; desc: string }[] = [
  { id: 'none', label: 'Original', desc: 'Sem ajuste' },
  { id: 'clean', label: 'Limpo', desc: 'Estúdio natural' },
  { id: 'warm', label: 'Quente', desc: 'Tom cinema' },
  { id: 'crisp', label: 'Definido', desc: 'Mais nitidez' },
  { id: 'soft_light', label: 'Anti-estouro', desc: 'Luz equilibrada' },
  { id: 'custom', label: 'Custom', desc: 'Ajuste manual' },
];

/** Same values as GRADE_PRESETS in engine/render/color_grade.py. */
const VALUES: Record<string, GradeValues> = {
  none: { brightness: 0, contrast: 1, saturation: 1, gamma: 1, sharpness: 0, warmth: 0, denoise: false, protect_highlights: false },
  clean: { brightness: 0, contrast: 1.05, saturation: 0.96, gamma: 1.04, sharpness: 0.45, warmth: 0, denoise: true, protect_highlights: true },
  warm: { brightness: 0, contrast: 1.07, saturation: 1.02, gamma: 1.03, sharpness: 0.5, warmth: 0.04, denoise: false, protect_highlights: true },
  crisp: { brightness: 0, contrast: 1.09, saturation: 0.98, gamma: 1.03, sharpness: 0.75, warmth: 0, denoise: true, protect_highlights: true },
  soft_light: { brightness: -0.02, contrast: 1.03, saturation: 0.92, gamma: 1.1, sharpness: 0.4, warmth: 0.01, denoise: true, protect_highlights: true },
};

/** The values that will really be used: a named preset wins over the numbers stored next to it. */
export function resolveGrade(g: VideoGrade): VideoGrade {
  return { ...g, ...VALUES[g.preset] };
}
