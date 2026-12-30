import { Component, EventEmitter, Input, Output } from '@angular/core';
import { SubtitleStyle } from '../../core/models/studio.models';
import { BridgeService } from '../../core/services/bridge.service';
import { SliderComponent } from './slider';
import { ToggleComponent } from './toggle';

@Component({
  selector: 'app-caption-style-controls',
  standalone: true,
  imports: [SliderComponent, ToggleComponent],
  template: `
    <div class="field">
      <label class="field-label">Fonte (vazio = Anton incluída)</label>
      <div class="input-group">
        <input
          type="text"
          class="mono"
          placeholder="Anton"
          [value]="style.font || ''"
          (change)="styleChange.emit({ font: text($event) || null })" />
        <button class="btn" (click)="browseFont()">Procurar</button>
      </div>
    </div>
    <div class="grid-auto" style="margin: 12px 0 14px">
      <app-slider
        label="Palavras / bloco"
        [min]="1"
        [max]="8"
        [step]="1"
        [decimals]="0"
        [value]="style.max_words"
        (valueChange)="styleChange.emit({ max_words: $event })" />
      <app-slider
        label="Tamanho"
        [min]="0.03"
        [max]="0.1"
        [step]="0.005"
        [decimals]="3"
        [value]="style.size"
        (valueChange)="styleChange.emit({ size: $event })" />
      <app-slider
        label="Posição vertical"
        [min]="0.15"
        [max]="0.88"
        [step]="0.01"
        [value]="style.position"
        (valueChange)="styleChange.emit({ position: $event })" />
    </div>
    <div class="grid-auto" style="margin-bottom: 12px">
      @for (c of colors; track c.key) {
        <div class="field">
          <label class="field-label">{{ c.label }}</label>
          <div class="input-group">
            <input type="color" [value]="style[c.key]" (input)="set(c.key, text($event))" />
            <input type="text" class="mono" [value]="style[c.key]" (change)="setColor(c.key, $event)" />
          </div>
        </div>
      }
    </div>
    @for (t of toggles; track t.key) {
      <app-toggle [label]="t.label" [checked]="style[t.key]" (checkedChange)="set(t.key, $event)" />
      @if (t.key === 'animate' && style.animate) {
        <div class="grid-auto" style="margin: 8px 0 14px">
          <app-slider
            label="Intensidade do pop"
            [min]="2"
            [max]="50"
            [step]="1"
            [decimals]="0"
            suffix="%"
            [value]="(style.pop_scale - 1) * 100"
            (valueChange)="styleChange.emit({ pop_scale: 1 + $event / 100 })" />
          <app-slider
            label="Duração do pop"
            [min]="40"
            [max]="600"
            [step]="10"
            [decimals]="0"
            suffix=" ms"
            [value]="style.pop_ms"
            (valueChange)="styleChange.emit({ pop_ms: $event })" />
        </div>
      }
    }
  `,
})
export class CaptionStyleControlsComponent {
  @Input({ required: true }) style!: SubtitleStyle;
  @Output() styleChange = new EventEmitter<Partial<SubtitleStyle>>();

  readonly colors = [
    { key: 'color', label: 'Texto' },
    { key: 'highlight', label: 'Destaque' },
    { key: 'stroke_color', label: 'Contorno' },
  ] as const;
  readonly toggles = [
    { key: 'uppercase', label: 'Maiúsculas' },
    { key: 'animate', label: 'Animação pop na palavra ativa' },
    { key: 'shadow', label: 'Sombra suave' },
    { key: 'pill', label: 'Caixa de destaque (pill)' },
  ] as const;

  constructor(private bridge: BridgeService) {}

  set<K extends keyof SubtitleStyle>(key: K, value: SubtitleStyle[K]): void {
    this.styleChange.emit({ [key]: value });
  }

  text(event: Event): string {
    return (event.target as HTMLInputElement).value.trim();
  }

  setColor(key: 'color' | 'highlight' | 'stroke_color', event: Event): void {
    const value = this.text(event);
    // Color names work too: the engine reads the same CSS names.
    if (/^(#[0-9a-f]{6}|[a-z]+)$/i.test(value) && CSS.supports('color', value)) this.set(key, value);
    else (event.target as HTMLInputElement).value = this.style[key];
  }

  async browseFont(): Promise<void> {
    const font = await this.bridge.pickFont();
    if (font) this.styleChange.emit({ font });
  }
}
