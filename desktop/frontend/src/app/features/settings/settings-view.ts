import { CommonModule } from '@angular/common';
import { Component, EventEmitter, OnDestroy, OnInit, Output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { BridgeService } from '../../core/services/bridge.service';
import { IconComponent } from '../../shared/components/icon';
import { SliderComponent } from '../../shared/components/slider';
import { StepperComponent } from '../../shared/components/stepper';
import { ToggleComponent } from '../../shared/components/toggle';

@Component({
  selector: 'app-settings-view',
  standalone: true,
  imports: [CommonModule, FormsModule, IconComponent, ToggleComponent, SliderComponent, StepperComponent],
  template: `
    <div class="view-enter">
      <div class="page-head">
        <div>
          <h1 class="page-title">Configurações</h1>
          <p class="page-subtitle">Ajuste modelos, renderização FFmpeg/GPU, acabamento e estilo animado.</p>
        </div>
        <button class="btn" (click)="bridge.reloadSettings()">
          <app-icon name="refresh" [size]="14" />
          Recarregar .env
        </button>
      </div>

      <div class="settings-layout">
        <div>
          <section class="panel">
            <div class="panel-head">
              <h2 class="panel-title">Inteligência Artificial</h2>
              <span class="panel-kicker">LLM</span>
            </div>
            <div class="grid-2" style="margin-bottom: 12px">
              <div class="field">
                <label class="field-label">Backend</label>
                <select [(ngModel)]="bridge.settings().backend">
                  <option value="gemini">Google Gemini</option>
                  <option value="openai">OpenAI / Ollama / LM Studio</option>
                </select>
              </div>
              <app-slider
                label="Temperatura"
                [min]="0"
                [max]="1.5"
                [step]="0.05"
                [decimals]="2"
                [value]="bridge.settings().temperature"
                (valueChange)="bridge.settings().temperature = $event" />
            </div>
            @if (bridge.settings().backend === 'gemini') {
              <div class="grid-2">
                <div class="field">
                  <label class="field-label">Modelo Gemini</label>
                  <input type="text" class="mono" [(ngModel)]="bridge.settings().gemini_model" />
                </div>
                <div class="field">
                  <label class="field-label">API Key</label>
                  <div class="input-group">
                    <input [type]="showKey() ? 'text' : 'password'" class="mono" [(ngModel)]="bridge.settings().gemini_api_key" />
                    <button class="btn btn-sm" (click)="showKey.set(!showKey())">
                      <app-icon [name]="showKey() ? 'eye-off' : 'eye'" [size]="14" />
                    </button>
                  </div>
                </div>
              </div>
            } @else {
              <div class="grid-2">
                <div class="field">
                  <label class="field-label">Modelo</label>
                  <input type="text" class="mono" [(ngModel)]="bridge.settings().openai_model" />
                </div>
                <div class="field">
                  <label class="field-label">Base URL</label>
                  <input type="text" class="mono" [(ngModel)]="bridge.settings().openai_base_url" />
                </div>
              </div>
            }
          </section>

          <section class="panel">
            <div class="panel-head">
              <h2 class="panel-title">Transcrição</h2>
              <span class="panel-kicker">Whisper</span>
            </div>
            <div class="grid-3">
              <div class="field">
                <label class="field-label">Engine</label>
                <select [(ngModel)]="bridge.settings().whisper_engine">
                  <option value="faster-whisper">faster-whisper</option>
                  <option value="openai-whisper">openai-whisper</option>
                </select>
              </div>
              <div class="field">
                <label class="field-label">Modelo</label>
                <select [(ngModel)]="bridge.settings().whisper_model">
                  <option value="tiny">tiny</option>
                  <option value="base">base</option>
                  <option value="small">small</option>
                  <option value="medium">medium</option>
                  <option value="large-v3">large-v3</option>
                  <option value="turbo">turbo</option>
                </select>
              </div>
              <div class="field">
                <label class="field-label">Idioma</label>
                <input type="text" class="mono" [(ngModel)]="bridge.settings().language" placeholder="auto" />
              </div>
            </div>
            <app-toggle
              label="Cache local (2 dias)"
              hint="Reutiliza vídeo, transcrição e propostas da IA por 48 horas."
              [checked]="bridge.settings().use_cache"
              (checkedChange)="bridge.settings().use_cache = $event" />
            <app-toggle
              label="Servidor whisper.cpp (API)"
              [checked]="bridge.settings().use_whisper_api"
              (checkedChange)="bridge.settings().use_whisper_api = $event" />
            @if (bridge.settings().use_whisper_api) {
              <div class="field" style="margin-top: 8px">
                <label class="field-label">URL do servidor</label>
                <input type="text" class="mono" [(ngModel)]="bridge.settings().whisper_api_url" />
              </div>
            }
          </section>

          <section class="panel">
            <div class="panel-head">
              <h2 class="panel-title">Renderização e acabamento</h2>
              <span class="panel-kicker">FFmpeg</span>
            </div>
            <div class="grid-2">
              <div class="field">
                <label class="field-label">Motor</label>
                <select [(ngModel)]="bridge.settings().render_engine">
                  <option value="ffmpeg">FFmpeg + libass</option>
                  <option value="moviepy">MoviePy (fallback)</option>
                </select>
              </div>
              <div class="field">
                <label class="field-label">Encoder H.264</label>
                <select [(ngModel)]="bridge.settings().video_encoder">
                  <option value="auto">Automático (GPU)</option>
                  <option value="h264_amf">AMD AMF</option>
                  <option value="h264_nvenc">NVIDIA NVENC</option>
                  <option value="h264_qsv">Intel QuickSync</option>
                  <option value="libx264">libx264 (CPU)</option>
                </select>
              </div>
            </div>
            <div class="grid-3">
              <div class="field">
                <label class="field-label">Enquadramento</label>
                <select [(ngModel)]="bridge.settings().crop">
                  <option value="auto">auto</option>
                  <option value="smart">smart (rostos/corpo)</option>
                  <option value="center">center</option>
                </select>
              </div>
              <div class="field">
                <label class="field-label">Largura</label>
                <app-stepper
                  [min]="240"
                  [max]="4320"
                  [step]="10"
                  suffix="px"
                  [value]="bridge.settings().width"
                  (valueChange)="bridge.settings().width = $event" />
              </div>
              <div class="field">
                <label class="field-label">Altura</label>
                <app-stepper
                  [min]="240"
                  [max]="4320"
                  [step]="10"
                  suffix="px"
                  [value]="bridge.settings().height"
                  (valueChange)="bridge.settings().height = $event" />
              </div>
            </div>
            <div class="grid-3" style="margin: 8px 0 14px">
              <app-slider
                label="Respiro início"
                [min]="0"
                [max]="1.0"
                [step]="0.05"
                suffix="s"
                [value]="bridge.settings().pad_start"
                (valueChange)="bridge.settings().pad_start = $event" />
              <app-slider
                label="Respiro fim"
                [min]="0"
                [max]="1.5"
                [step]="0.05"
                suffix="s"
                [value]="bridge.settings().pad_end"
                (valueChange)="bridge.settings().pad_end = $event" />
              <app-slider
                label="Fade-out áudio"
                [min]="0"
                [max]="1.5"
                [step]="0.05"
                suffix="s"
                [value]="bridge.settings().audio_fade_out"
                (valueChange)="bridge.settings().audio_fade_out = $event" />
            </div>
            <app-toggle
              label="Ajuste fino às palavras"
              hint="Evita cortar fala no meio e busca pontuação final."
              [checked]="bridge.settings().snap_words"
              (checkedChange)="bridge.settings().snap_words = $event" />
            <app-toggle
              label="Zoom dinâmico sutil"
              hint="Aproximação contínua suave (1.0× → 1.06×)."
              [checked]="bridge.settings().dynamic_zoom"
              (checkedChange)="bridge.settings().dynamic_zoom = $event" />
            <app-toggle
              label="Barra de progresso no vídeo"
              [checked]="bridge.settings().progress_bar"
              (checkedChange)="bridge.settings().progress_bar = $event" />
          </section>

          <section class="panel">
            <div class="panel-head">
              <h2 class="panel-title">Cor, iluminação e definição</h2>
              <span class="panel-kicker">Color grade</span>
            </div>
            <div class="preset-grid">
              @for (p of gradePresets; track p.id) {
                <button
                  type="button"
                  class="preset-btn"
                  [class.active]="bridge.settings().grade.preset === p.id"
                  (click)="applyGradePreset(p.id)">
                  <span class="preset-name">{{ p.label }}</span>
                  <span class="preset-sub">{{ p.desc }}</span>
                </button>
              }
            </div>
            <div class="grid-3" style="margin: 14px 0 12px">
              <app-slider
                label="Brilho"
                [min]="-0.25"
                [max]="0.25"
                [step]="0.01"
                [decimals]="2"
                [value]="bridge.settings().grade.brightness"
                (valueChange)="setCustomGrade('brightness', $event)" />
              <app-slider
                label="Contraste"
                [min]="0.75"
                [max]="1.35"
                [step]="0.01"
                [decimals]="2"
                [value]="bridge.settings().grade.contrast"
                (valueChange)="setCustomGrade('contrast', $event)" />
              <app-slider
                label="Saturação"
                [min]="0.6"
                [max]="1.4"
                [step]="0.01"
                [decimals]="2"
                [value]="bridge.settings().grade.saturation"
                (valueChange)="setCustomGrade('saturation', $event)" />
            </div>
            <div class="grid-3" style="margin-bottom: 12px">
              <app-slider
                label="Iluminação (gamma)"
                [min]="0.8"
                [max]="1.3"
                [step]="0.01"
                [decimals]="2"
                [value]="bridge.settings().grade.gamma"
                (valueChange)="setCustomGrade('gamma', $event)" />
              <app-slider
                label="Nitidez"
                [min]="0"
                [max]="1.2"
                [step]="0.05"
                [decimals]="2"
                [value]="bridge.settings().grade.sharpness"
                (valueChange)="setCustomGrade('sharpness', $event)" />
              <app-slider
                label="Temperatura"
                [min]="-0.08"
                [max]="0.08"
                [step]="0.01"
                [decimals]="2"
                [value]="bridge.settings().grade.warmth"
                (valueChange)="setCustomGrade('warmth', $event)" />
            </div>
            <app-toggle
              label="Proteger luzes estouradas"
              hint="Suaviza paredes brancas e LEDs de palco sem apagar o rosto."
              [checked]="bridge.settings().grade.protect_highlights"
              (checkedChange)="setCustomGrade('protect_highlights', $event)" />
            <app-toggle
              label="Redução leve de ruído"
              hint="Limpa granulação de stream/ISO alto antes de aplicar nitidez."
              [checked]="bridge.settings().grade.denoise"
              (checkedChange)="setCustomGrade('denoise', $event)" />
          </section>

          <section class="panel">
            <div class="panel-head">
              <h2 class="panel-title">Legendas animadas</h2>
              <span class="panel-kicker">libass</span>
            </div>
            <div class="field">
              <label class="field-label">Fonte (vazio = Anton incluída)</label>
              <div class="input-group">
                <input type="text" class="mono" [(ngModel)]="bridge.settings().subtitles.font" placeholder="Anton" />
                <button class="btn" (click)="browseFont.emit()">Procurar</button>
              </div>
            </div>
            <div class="grid-3" style="margin: 12px 0 14px">
              <app-slider
                label="Palavras / bloco"
                [min]="1"
                [max]="8"
                [step]="1"
                [decimals]="0"
                [value]="bridge.settings().subtitles.max_words"
                (valueChange)="bridge.settings().subtitles.max_words = $event" />
              <app-slider
                label="Tamanho"
                [min]="0.03"
                [max]="0.1"
                [step]="0.005"
                [decimals]="3"
                [value]="bridge.settings().subtitles.size"
                (valueChange)="bridge.settings().subtitles.size = $event" />
              <app-slider
                label="Posição vertical"
                [min]="0.15"
                [max]="0.88"
                [step]="0.01"
                [decimals]="2"
                [value]="bridge.settings().subtitles.position"
                (valueChange)="bridge.settings().subtitles.position = $event" />
            </div>
            <div class="grid-3" style="margin-bottom: 12px">
              <div class="field">
                <label class="field-label">Texto</label>
                <div class="input-group">
                  <input type="color" [(ngModel)]="bridge.settings().subtitles.color" />
                  <input type="text" class="mono" [(ngModel)]="bridge.settings().subtitles.color" />
                </div>
              </div>
              <div class="field">
                <label class="field-label">Destaque</label>
                <div class="input-group">
                  <input type="color" [(ngModel)]="bridge.settings().subtitles.highlight" />
                  <input type="text" class="mono" [(ngModel)]="bridge.settings().subtitles.highlight" />
                </div>
              </div>
              <div class="field">
                <label class="field-label">Contorno</label>
                <div class="input-group">
                  <input type="color" [(ngModel)]="bridge.settings().subtitles.stroke_color" />
                  <input type="text" class="mono" [(ngModel)]="bridge.settings().subtitles.stroke_color" />
                </div>
              </div>
            </div>
            <app-toggle
              label="Maiúsculas"
              [checked]="bridge.settings().subtitles.uppercase"
              (checkedChange)="bridge.settings().subtitles.uppercase = $event" />
            <app-toggle
              label="Animação pop na palavra ativa"
              [checked]="bridge.settings().subtitles.animate"
              (checkedChange)="bridge.settings().subtitles.animate = $event" />
            <app-toggle
              label="Sombra suave"
              [checked]="bridge.settings().subtitles.shadow"
              (checkedChange)="bridge.settings().subtitles.shadow = $event" />
            <app-toggle
              label="Caixa de destaque (pill)"
              [checked]="bridge.settings().subtitles.pill"
              (checkedChange)="bridge.settings().subtitles.pill = $event" />
          </section>
        </div>

        <section class="panel" style="position: sticky; top: 0">
          <div class="panel-head">
            <h2 class="panel-title">Prévia 9:16</h2>
            <span class="panel-kicker">Ao vivo</span>
          </div>
          <div class="preview-stage">
            <div class="preview-bg" [style.filter]="getPreviewGradeFilter()"></div>
            <div
              class="preview-caption"
              [style.top.%]="bridge.settings().subtitles.position * 100"
              [style.font-size.px]="bridge.settings().subtitles.size * 340"
              [style.text-transform]="bridge.settings().subtitles.uppercase ? 'uppercase' : 'none'"
              [style.text-shadow]="bridge.settings().subtitles.shadow ? '0 3px 10px rgba(0,0,0,0.85)' : 'none'">
              @for (w of previewWords; track $index; let i = $index) {
                <span
                  class="preview-word"
                  [style.color]="getPreviewColor(activeWord() === i)"
                  [style.background]="bridge.settings().subtitles.pill && activeWord() === i ? bridge.settings().subtitles.highlight : 'transparent'"
                  [style.transform]="bridge.settings().subtitles.animate && activeWord() === i ? 'scale(1.16) translateY(-2px)' : 'scale(1)'">
                  {{ w }}
                </span>
              }
            </div>
            @if (bridge.settings().progress_bar) {
              <div class="preview-progress" [style.background]="bridge.settings().subtitles.highlight"></div>
            }
          </div>
          <p class="field-hint" style="text-align: center; margin-top: 12px">
            Simulação em tempo real da animação, destaque e posição vertical.
          </p>
        </section>
      </div>
    </div>
  `,
})
export class SettingsViewComponent implements OnInit, OnDestroy {
  @Output() browseFont = new EventEmitter<void>();

  readonly showKey = signal(false);
  readonly previewWords = ['Deus', 'é', 'fiel'];
  readonly activeWord = signal(1);
  private timer?: ReturnType<typeof setInterval>;

  readonly gradePresets = [
    { id: 'none', label: 'Original', desc: 'Sem ajuste' },
    { id: 'clean', label: 'Limpo', desc: 'Estúdio natural' },
    { id: 'warm', label: 'Quente', desc: 'Tom cinema' },
    { id: 'crisp', label: 'Definido', desc: 'Mais nitidez' },
    { id: 'soft_light', label: 'Anti-estouro', desc: 'Luz equilibrada' },
    { id: 'custom', label: 'Custom', desc: 'Ajuste manual' },
  ];

  private readonly presetValues: Record<string, Record<string, number | boolean>> = {
    none: { brightness: 0, contrast: 1, saturation: 1, gamma: 1, sharpness: 0, warmth: 0, denoise: false, protect_highlights: false },
    clean: { brightness: 0, contrast: 1.05, saturation: 0.96, gamma: 1.04, sharpness: 0.45, warmth: 0, denoise: true, protect_highlights: true },
    warm: { brightness: 0, contrast: 1.07, saturation: 1.02, gamma: 1.03, sharpness: 0.5, warmth: 0.04, denoise: false, protect_highlights: true },
    crisp: { brightness: 0, contrast: 1.09, saturation: 0.98, gamma: 1.03, sharpness: 0.75, warmth: 0, denoise: true, protect_highlights: true },
    soft_light: { brightness: -0.02, contrast: 1.03, saturation: 0.92, gamma: 1.1, sharpness: 0.4, warmth: 0.01, denoise: true, protect_highlights: true },
  };

  constructor(public bridge: BridgeService) {}

  applyGradePreset(id: string): void {
    const g = this.bridge.settings().grade;
    g.preset = id;
    const vals = this.presetValues[id];
    if (vals) {
      Object.assign(g, vals);
    }
  }

  setCustomGrade(field: string, value: number | boolean): void {
    const g = this.bridge.settings().grade as unknown as Record<string, string | number | boolean>;
    g[field] = value;
    g['preset'] = 'custom';
  }

  getPreviewGradeFilter(): string {
    const g = this.bridge.settings().grade;
    const br = (1 + (g.brightness || 0) + ((g.gamma || 1) - 1) * 0.45).toFixed(2);
    const ct = (g.contrast || 1).toFixed(2);
    const sat = (g.saturation || 1).toFixed(2);
    const sepia = g.warmth > 0 ? (g.warmth * 2.2).toFixed(2) : '0';
    return `brightness(${br}) contrast(${ct}) saturate(${sat}) sepia(${sepia})`;
  }

  ngOnInit(): void {
    this.timer = setInterval(() => {
      this.activeWord.update((i) => (i + 1) % this.previewWords.length);
    }, 680);
  }

  ngOnDestroy(): void {
    if (this.timer) clearInterval(this.timer);
  }

  getPreviewColor(isActive: boolean): string {
    const st = this.bridge.settings().subtitles;
    if (!isActive) return st.color || '#FFFFFF';
    if (!st.pill) return st.highlight || '#E5A93C';
    const hex = (st.highlight || '#E5A93C').replace('#', '');
    if (hex.length !== 6) return '#111111';
    const r = parseInt(hex.slice(0, 2), 16);
    const g = parseInt(hex.slice(2, 4), 16);
    const b = parseInt(hex.slice(4, 6), 16);
    return 0.299 * r + 0.587 * g + 0.114 * b > 145 ? '#0C0C0E' : '#FFFFFF';
  }
}
