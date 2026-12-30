import { CommonModule } from '@angular/common';
import { Component, OnDestroy, OnInit, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { resolveGrade } from '../../core/models/grade-presets';
import { Settings } from '../../core/models/studio.models';
import { AiCheck, BridgeService } from '../../core/services/bridge.service';
import { CaptionStyleControlsComponent } from '../../shared/components/caption-style-controls';
import { GradeControlsComponent } from '../../shared/components/grade-controls';
import { IconComponent } from '../../shared/components/icon';
import { SliderComponent } from '../../shared/components/slider';
import { StepperComponent } from '../../shared/components/stepper';
import { ToggleComponent } from '../../shared/components/toggle';

@Component({
  selector: 'app-settings-view',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    IconComponent,
    ToggleComponent,
    SliderComponent,
    StepperComponent,
    CaptionStyleControlsComponent,
    GradeControlsComponent,
  ],
  template: `
    <div class="view-enter">
      <div class="page-head">
        <div>
          <h1 class="page-title">Configurações</h1>
          <p class="page-subtitle">Valem para todos os cortes e são salvas automaticamente.</p>
        </div>
        <button class="btn" title="Descarta o que foi alterado aqui. Os valores do arquivo .env, se houver, continuam valendo" (click)="bridge.resetSettings()">
          <app-icon name="refresh" [size]="14" />
          Restaurar padrões
        </button>
      </div>

      <div class="settings-layout">
        <div>
          <section class="panel">
            <div class="panel-head">
              <h2 class="panel-title">Inteligência Artificial</h2>
              <span class="panel-kicker">LLM</span>
            </div>
            <div class="segmented three">
              @for (b of backends; track b.id) {
                <button class="seg-btn" [class.active]="bridge.settings().backend === b.id" (click)="setBackend(b.id)">
                  {{ b.label }}
                </button>
              }
            </div>

            @switch (bridge.settings().backend) {
              @case ('openai') {
                <p class="field-hint" style="margin: 0 0 12px">
                  Qualquer servidor compatível com a API da OpenAI. Endereço comum de cada programa:
                  @for (s of localServers; track s.name) {
                    <button class="link" (click)="setAi({ openai_base_url: s.url })">{{ s.name }}</button>
                    @if (!$last) {
                      <span>·</span>
                    }
                  }
                </p>
                <div class="grid-2">
                  <div class="field">
                    <label class="field-label">Endereço (base URL)</label>
                    <input
                      type="text"
                      class="mono"
                      placeholder="http://localhost:11434/v1"
                      [value]="bridge.settings().openai_base_url"
                      (change)="setAi({ openai_base_url: value($event) })" />
                  </div>
                  <div class="field">
                    <label class="field-label">Modelo</label>
                    <input
                      type="text"
                      class="mono"
                      list="ai-models"
                      [value]="bridge.settings().openai_model"
                      (change)="setAi({ openai_model: value($event) })" />
                    <datalist id="ai-models">
                      @for (m of check()?.models ?? []; track m) {
                        <option [value]="m"></option>
                      }
                    </datalist>
                  </div>
                </div>
                <div class="grid-2">
                  <div class="field">
                    <label class="field-label">Chave de API (se o servidor pedir)</label>
                    <input
                      type="password"
                      class="mono"
                      placeholder="none"
                      [value]="bridge.settings().openai_api_key"
                      (change)="setAi({ openai_api_key: value($event) || 'none' })" />
                  </div>
                  <div class="field">
                    <label class="field-label">Letras da transcrição por pedido</label>
                    <input
                      type="text"
                      inputmode="numeric"
                      class="mono"
                      placeholder="automático"
                      [value]="bridge.settings().chunk_chars ?? ''"
                      (change)="setAi({ chunk_chars: number($event) })" />
                    <span class="field-hint">Diminua se o modelo tiver pouco contexto.</span>
                  </div>
                </div>
              }
              @case ('gemini') {
                <div class="grid-2">
                  <div class="field">
                    <label class="field-label">Modelo Gemini</label>
                    <input
                      type="text"
                      class="mono"
                      [value]="bridge.settings().gemini_model"
                      (change)="setAi({ gemini_model: value($event) })" />
                  </div>
                  <div class="field">
                    <label class="field-label">Chave de API</label>
                    <div class="input-group">
                      <input
                        [type]="showKey() ? 'text' : 'password'"
                        class="mono"
                        [value]="bridge.settings().gemini_api_key || ''"
                        (change)="setAi({ gemini_api_key: value($event) })" />
                      <button class="btn btn-sm" title="Mostrar ou esconder a chave" (click)="showKey.set(!showKey())">
                        <app-icon [name]="showKey() ? 'eye-off' : 'eye'" [size]="14" />
                      </button>
                    </div>
                  </div>
                </div>
              }
              @default {
                <p class="field-hint" style="margin: 0">
                  Os trechos são escolhidos por regras: frases completas, ritmo da fala e palavras de impacto. Funciona
                  sem internet e na hora, mas títulos e descrições ficam por sua conta.
                </p>
              }
            }

            @if (bridge.settings().backend !== 'none') {
              <app-slider
                label="Temperatura"
                [min]="0"
                [max]="1.5"
                [step]="0.05"
                [value]="bridge.settings().temperature"
                (valueChange)="bridge.set({ temperature: $event })" />
              <div class="ai-check">
                <button class="btn" [disabled]="testing()" (click)="test()">
                  <app-icon name="refresh" [size]="13" />
                  {{ testing() ? 'Testando…' : 'Testar conexão' }}
                </button>
                @if (check(); as c) {
                  <span [class.good]="c.ok" [class.bad]="!c.ok">{{ c.message }}</span>
                } @else {
                  <span class="field-hint">Se a IA falhar durante a análise, os trechos são escolhidos sem ela.</span>
                }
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
                <select [ngModel]="bridge.settings().whisper_engine" (ngModelChange)="bridge.set({ whisper_engine: $event })">
                  <option value="faster-whisper">faster-whisper</option>
                  @if (bridge.optional()['openai-whisper'] || bridge.settings().whisper_engine === 'openai-whisper') {
                    <option value="openai-whisper">openai-whisper</option>
                  }
                </select>
              </div>
              <div class="field">
                <label class="field-label">Modelo</label>
                <select [ngModel]="bridge.settings().whisper_model" (ngModelChange)="bridge.set({ whisper_model: $event })">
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
                <input type="text" class="mono" [ngModel]="bridge.settings().language" (ngModelChange)="bridge.set({ language: $event })" placeholder="auto" />
              </div>
            </div>
            <app-toggle
              label="Reaproveitar análises"
              hint="Guarda vídeo, transcrição e propostas por 48 horas. Os vídeos dos seus projetos não expiram."
              [checked]="bridge.settings().use_cache"
              (checkedChange)="bridge.set({ use_cache: $event })" />
            <app-toggle
              label="Servidor whisper.cpp (API)"
              [checked]="bridge.settings().use_whisper_api"
              (checkedChange)="bridge.set({ use_whisper_api: $event })" />
            @if (bridge.settings().use_whisper_api) {
              <div class="field" style="margin-top: 8px">
                <label class="field-label">URL do servidor</label>
                <input type="text" class="mono" [ngModel]="bridge.settings().whisper_api_url" (ngModelChange)="bridge.set({ whisper_api_url: $event })" />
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
                <select [ngModel]="bridge.settings().render_engine" (ngModelChange)="bridge.set({ render_engine: $event })">
                  <option value="ffmpeg">FFmpeg + libass</option>
                  @if (bridge.optional()['moviepy'] || bridge.settings().render_engine === 'moviepy') {
                    <option value="moviepy">MoviePy (fallback)</option>
                  }
                </select>
              </div>
              <div class="field">
                <label class="field-label">Encoder H.264</label>
                <select [ngModel]="bridge.settings().video_encoder" (ngModelChange)="bridge.set({ video_encoder: $event })">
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
                <select [ngModel]="bridge.settings().crop" (ngModelChange)="bridge.set({ crop: $event })">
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
                  (valueChange)="bridge.set({ width: $event })" />
              </div>
              <div class="field">
                <label class="field-label">Altura</label>
                <app-stepper
                  [min]="240"
                  [max]="4320"
                  [step]="10"
                  suffix="px"
                  [value]="bridge.settings().height"
                  (valueChange)="bridge.set({ height: $event })" />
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
                (valueChange)="bridge.set({ pad_start: $event })" />
              <app-slider
                label="Respiro fim"
                [min]="0"
                [max]="1.5"
                [step]="0.05"
                suffix="s"
                [value]="bridge.settings().pad_end"
                (valueChange)="bridge.set({ pad_end: $event })" />
              <app-slider
                label="Fade-out áudio"
                [min]="0"
                [max]="1.5"
                [step]="0.05"
                suffix="s"
                [value]="bridge.settings().audio_fade_out"
                (valueChange)="bridge.set({ audio_fade_out: $event })" />
            </div>
            <app-toggle
              label="Ajuste fino às palavras"
              hint="Evita cortar fala no meio e busca pontuação final."
              [checked]="bridge.settings().snap_words"
              (checkedChange)="bridge.set({ snap_words: $event })" />
            <app-toggle
              label="Zoom dinâmico sutil"
              hint="Aproximação contínua suave (1.0× → 1.06×)."
              [checked]="bridge.settings().dynamic_zoom"
              (checkedChange)="bridge.set({ dynamic_zoom: $event })" />
            <app-toggle
              label="Barra de progresso no vídeo"
              [checked]="bridge.settings().progress_bar"
              (checkedChange)="bridge.set({ progress_bar: $event })" />
          </section>

          <section class="panel">
            <div class="panel-head">
              <h2 class="panel-title">Cor, iluminação e definição</h2>
              <span class="panel-kicker">Color grade</span>
            </div>
            <app-grade-controls [grade]="bridge.settings().grade" (gradeChange)="bridge.setGrade($event)" />
          </section>

          <section class="panel">
            <div class="panel-head">
              <h2 class="panel-title">Legendas animadas</h2>
              <span class="panel-kicker">libass</span>
            </div>
            <app-caption-style-controls [style]="bridge.settings().subtitles" (styleChange)="bridge.setSubtitles($event)" />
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
                  [class.pop]="bridge.settings().subtitles.animate && activeWord() === i"
                  [style.--pop-scale]="bridge.settings().subtitles.pop_scale"
                  [style.--pop-time]="bridge.settings().subtitles.pop_ms + 'ms'">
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
  readonly showKey = signal(false);
  readonly previewWords = ['Deus', 'é', 'fiel'];
  readonly activeWord = signal(1);
  private timer?: ReturnType<typeof setInterval>;

  readonly check = signal<AiCheck | null>(null);
  readonly testing = signal(false);
  readonly backends = [
    { id: 'openai', label: 'IA local (servidor próprio)' },
    { id: 'gemini', label: 'Google Gemini' },
    { id: 'none', label: 'Sem IA' },
  ];
  readonly localServers = [
    { name: 'Ollama', url: 'http://localhost:11434/v1' },
    { name: 'LM Studio', url: 'http://localhost:1234/v1' },
    { name: 'llama.cpp', url: 'http://localhost:8080/v1' },
  ];

  constructor(public bridge: BridgeService) {}

  value(event: Event): string {
    return (event.target as HTMLInputElement).value.trim();
  }

  /** null = decided by the engine. */
  number(event: Event): number | null {
    return Number(this.value(event).replace(/\D/g, '')) || null;
  }

  setBackend(backend: string): void {
    this.setAi({ backend });
  }

  /** A previous test result says nothing about the new values. */
  setAi(patch: Partial<Settings>): void {
    this.check.update((c) => ('openai_model' in patch && c ? { ...c, ok: false, message: 'Teste de novo com este modelo.' } : null));
    this.bridge.set(patch);
  }

  async test(): Promise<void> {
    this.testing.set(true);
    this.check.set(null);
    try {
      const result = await this.bridge.testAi();
      if (result.base_url) this.bridge.set({ openai_base_url: result.base_url });
      this.check.set(result);
    } catch (err) {
      this.check.set({ ok: false, message: (err as Error).message, models: [], seconds: 0 });
    } finally {
      this.testing.set(false);
    }
  }

  getPreviewGradeFilter(): string {
    const g = resolveGrade(this.bridge.settings().grade);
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
