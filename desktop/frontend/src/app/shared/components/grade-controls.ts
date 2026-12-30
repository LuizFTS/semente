import { Component, EventEmitter, Input, Output } from '@angular/core';
import { GRADE_PRESETS, resolveGrade } from '../../core/models/grade-presets';
import { VideoGrade } from '../../core/models/studio.models';
import { SliderComponent } from './slider';
import { ToggleComponent } from './toggle';

@Component({
  selector: 'app-grade-controls',
  standalone: true,
  imports: [SliderComponent, ToggleComponent],
  template: `
    <div class="preset-grid">
      @for (p of presets; track p.id) {
        <button
          type="button"
          class="preset-btn"
          [class.active]="grade.preset === p.id"
          (click)="gradeChange.emit({ preset: p.id })">
          <span class="preset-name">{{ p.label }}</span>
          <span class="preset-sub">{{ p.desc }}</span>
        </button>
      }
    </div>
    <div class="grid-auto" style="margin: 14px 0 12px">
      @for (s of sliders; track s.key) {
        <app-slider
          [label]="s.label"
          [min]="s.min"
          [max]="s.max"
          [step]="s.step"
          [value]="values[s.key]"
          (valueChange)="tweak(s.key, $event)" />
      }
    </div>
    <app-toggle
      label="Proteger luzes estouradas"
      hint="Suaviza paredes brancas e LEDs de palco sem apagar o rosto."
      [checked]="values.protect_highlights"
      (checkedChange)="tweak('protect_highlights', $event)" />
    <app-toggle
      label="Redução leve de ruído"
      hint="Limpa granulação de stream/ISO alto antes de aplicar nitidez."
      [checked]="values.denoise"
      (checkedChange)="tweak('denoise', $event)" />
  `,
})
export class GradeControlsComponent {
  @Input({ required: true }) grade!: VideoGrade;
  @Output() gradeChange = new EventEmitter<Partial<VideoGrade>>();

  readonly presets = GRADE_PRESETS;
  readonly sliders = [
    { key: 'brightness', label: 'Brilho', min: -0.25, max: 0.25, step: 0.01 },
    { key: 'contrast', label: 'Contraste', min: 0.75, max: 1.35, step: 0.01 },
    { key: 'saturation', label: 'Saturação', min: 0.6, max: 1.4, step: 0.01 },
    { key: 'gamma', label: 'Iluminação (gamma)', min: 0.8, max: 1.3, step: 0.01 },
    { key: 'sharpness', label: 'Nitidez', min: 0, max: 1.2, step: 0.05 },
    { key: 'warmth', label: 'Temperatura', min: -0.08, max: 0.08, step: 0.01 },
  ] as const;

  get values(): VideoGrade {
    return resolveGrade(this.grade);
  }

  /** Any manual change starts from what the preset really applies. */
  tweak<K extends keyof VideoGrade>(key: K, value: VideoGrade[K]): void {
    this.gradeChange.emit({ ...this.values, [key]: value, preset: 'custom' });
  }
}
