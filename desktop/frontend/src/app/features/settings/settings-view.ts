import { CommonModule } from '@angular/common';
import { Component, DestroyRef, OnDestroy, OnInit, computed, effect, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { resolveGrade } from '../../core/models/grade-presets';
import {
  Settings,
  TARGET_LANGUAGES,
  normalizeVideoLanguage,
  videoLanguageOptions,
} from '../../core/models/studio.models';
import { AiCheck, BridgeService } from '../../core/services/bridge.service';
import { AI_MODES, AI_PROVIDERS, AiMode, aiMode, backendForMode } from '../../core/utils/ai-providers';
import {
  buildVoiceOptions,
  shouldClearVoiceOnLanguageChange,
  voiceForEngine,
} from '../../core/utils/voices';
import { CaptionStyleControlsComponent } from '../../shared/components/caption-style-controls';
import { GradeControlsComponent } from '../../shared/components/grade-controls';
import { IconComponent } from '../../shared/components/icon';
import { SliderComponent } from '../../shared/components/slider';
import { StepperComponent } from '../../shared/components/stepper';
import { ToggleComponent } from '../../shared/components/toggle';
import { VoiceControl } from '../../shared/voice-control';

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
              @for (m of aiModes; track m.id) {
                <button class="seg-btn" [class.active]="mode() === m.id" (click)="setMode(m.id)">
                  {{ m.label }}
                </button>
              }
            </div>

            @switch (mode()) {
              @case ('local') {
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
              @case ('external') {
                <div class="field">
                  <label class="field-label" for="ai-provider">Provedor</label>
                  <select id="ai-provider" (change)="setAi({ backend: value($event) })">
                    @for (p of aiProviders; track p.id) {
                      <option [value]="p.id" [selected]="p.id === provider().id">{{ p.label }}</option>
                    }
                  </select>
                </div>
                <div class="grid-2">
                  <div class="field">
                    <label class="field-label" for="ai-key">Chave de API</label>
                    <div class="input-group">
                      <input
                        id="ai-key"
                        [type]="showKey() ? 'text' : 'password'"
                        class="mono"
                        autocomplete="off"
                        [value]="bridge.settings()[provider().key] || ''"
                        (change)="setProvider('key', value($event))" />
                      <button type="button" class="btn btn-sm" title="Mostrar ou esconder a chave" (click)="showKey.set(!showKey())">
                        <app-icon [name]="showKey() ? 'eye-off' : 'eye'" [size]="14" />
                      </button>
                    </div>
                  </div>
                  <div class="field">
                    <label class="field-label" for="ai-model">Modelo</label>
                    <input
                      id="ai-model"
                      type="text"
                      class="mono"
                      list="ai-cloud-models"
                      [value]="bridge.settings()[provider().model] || ''"
                      (change)="setProvider('model', value($event))" />
                    <datalist id="ai-cloud-models">
                      @for (m of check()?.models ?? []; track m) {
                        <option [value]="m"></option>
                      }
                    </datalist>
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

            @if (mode() !== 'none') {
              @if (bridge.settings().backend !== 'anthropic') {
                <app-slider
                  label="Temperatura"
                  [min]="0"
                  [max]="1.5"
                  [step]="0.05"
                  [value]="bridge.settings().temperature"
                  (valueChange)="bridge.set({ temperature: $event })" />
              }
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
                <label class="field-label" for="transcribe-language">Idioma</label>
                <select
                  id="transcribe-language"
                  [ngModel]="selectedVideoLanguage()"
                  (ngModelChange)="setVideoLanguage($event)">
                  @for (lang of languageOptions(); track lang.code) {
                    <option [value]="lang.code">{{ lang.label }}</option>
                  }
                </select>
              </div>
            </div>
            <app-toggle
              label="Reaproveitar análises"
              hint="Ao analisar o mesmo vídeo de novo, usa a transcrição e as notas guardadas no projeto. Desligue para refazer tudo."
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
              <h2 class="panel-title">Voz e tradução</h2>
              <span class="panel-kicker">TTS</span>
            </div>
            <div class="field">
              <label class="field-label" for="tts-target-language">Traduzir para</label>
              <select
                id="tts-target-language"
                [ngModel]="bridge.settings().target_language"
                (ngModelChange)="setTargetLanguage($event)">
                @for (lang of targetLanguages; track lang.code) {
                  <option [value]="lang.code">{{ lang.label }}</option>
                }
              </select>
            </div>
            <div class="field">
              <span class="field-label" id="tts-engine-label">Voz gerada por</span>
              <div class="segmented" role="group" aria-labelledby="tts-engine-label">
                @for (b of ttsBackends; track b.id) {
                  <button
                    type="button"
                    class="seg-btn"
                    [class.active]="bridge.settings().tts_backend === b.id"
                    (click)="setVoiceSettings({ tts_backend: b.id })">
                    {{ b.label }}
                  </button>
                }
              </div>
            </div>

            @if (bridge.settings().tts_backend === 'server') {
              <p class="field-hint" style="margin: 0 0 12px">
                Qualquer servidor compatível com o endpoint <span class="mono">/v1/audio/speech</span> da OpenAI.
              </p>
              <div class="grid-2">
                <div class="field">
                  <label class="field-label" for="tts-base-url">Endereço</label>
                  <input
                    id="tts-base-url"
                    type="text"
                    class="mono"
                    [value]="bridge.settings().tts_base_url"
                    (change)="setVoiceSettings({ tts_base_url: value($event) })" />
                </div>
                <div class="field">
                  <label class="field-label" for="tts-model">Modelo</label>
                  <input
                    id="tts-model"
                    type="text"
                    class="mono"
                    placeholder="automático"
                    [value]="bridge.settings().tts_model"
                    (change)="setVoiceSettings({ tts_model: value($event) })" />
                </div>
              </div>
              <div class="grid-2">
                <div class="field">
                  <label class="field-label" for="tts-api-key">Chave de API (se o servidor pedir)</label>
                  <input
                    id="tts-api-key"
                    type="password"
                    class="mono"
                    placeholder="none"
                    [value]="bridge.settings().tts_api_key"
                    (change)="setVoiceSettings({ tts_api_key: value($event) || 'none' })" />
                </div>
                <div class="field">
                  <label class="field-label" for="tts-server-voice">Voz</label>
                  @if (voice.useTextInput()) {
                    <input
                      id="tts-server-voice"
                      type="text"
                      class="mono"
                      placeholder="Automática"
                      [value]="bridge.settings().tts_voice"
                      (change)="setVoiceSettings({ tts_voice: value($event) })" />
                  } @else {
                    <select
                      id="tts-server-voice"
                      [disabled]="voice.loading()"
                      (change)="setVoiceSettings({ tts_voice: value($event) })">
                      @for (v of voiceOptions(); track v.id) {
                        <option [value]="v.id" [selected]="v.id === bridge.settings().tts_voice">{{ v.label }}</option>
                      }
                    </select>
                  }
                  @if (voice.error()) {
                    <span class="field-hint">{{ voice.error() }}</span>
                  }
                </div>
              </div>
            } @else {
              <p class="field-hint" style="margin: 0 0 12px">
                Usa a chave do Gemini do painel Inteligência Artificial.
                @if (!hasGeminiKey()) {
                  Nenhuma chave informada ainda.
                }
              </p>
              <div class="grid-2">
                <div class="field">
                  <label class="field-label" for="gemini-tts-model">Modelo</label>
                  <input
                    id="gemini-tts-model"
                    type="text"
                    class="mono"
                    [value]="bridge.settings().gemini_tts_model"
                    (change)="setVoiceSettings({ gemini_tts_model: value($event) })" />
                </div>
                <div class="field">
                  <label class="field-label" for="gemini-tts-voice">Voz</label>
                  @if (voice.useTextInput()) {
                    <input
                      id="gemini-tts-voice"
                      type="text"
                      class="mono"
                      [value]="bridge.settings().gemini_tts_voice"
                      (change)="setVoiceSettings({ gemini_tts_voice: value($event) })" />
                  } @else {
                    <select
                      id="gemini-tts-voice"
                      [disabled]="voice.loading()"
                      (change)="setVoiceSettings({ gemini_tts_voice: value($event) })">
                      @for (v of voiceOptions(); track v.id) {
                        <option [value]="v.id" [selected]="v.id === bridge.settings().gemini_tts_voice">{{ v.label }}</option>
                      }
                    </select>
                  }
                  @if (voice.error()) {
                    <span class="field-hint">{{ voice.error() }}</span>
                  }
                </div>
              </div>
              @if (bridge.settings().backend !== 'gemini' && !hasGeminiKey()) {
                <div class="field">
                  <label class="field-label" for="tts-gemini-api-key">Chave de API Gemini</label>
                  <div class="input-group">
                    <input
                      id="tts-gemini-api-key"
                      [type]="showKey() ? 'text' : 'password'"
                      class="mono"
                      [value]="bridge.settings().gemini_api_key || ''"
                      (change)="setVoiceSettings({ gemini_api_key: value($event) })" />
                    <button type="button" class="btn btn-sm" title="Mostrar ou esconder a chave" (click)="showKey.set(!showKey())">
                      <app-icon [name]="showKey() ? 'eye-off' : 'eye'" [size]="14" />
                    </button>
                  </div>
                </div>
              }
            }

            <div class="ai-check">
              <button type="button" class="btn" [disabled]="voice.testing()" (click)="testVoice()">
                <app-icon name="refresh" [size]="13" />
                {{ voice.testing() ? 'Gerando…' : 'Testar voz' }}
              </button>
              @if (voice.testResult(); as r) {
                <span [class.good]="r.ok" [class.bad]="!r.ok">{{ r.message }}</span>
              } @else if (bridge.settings().tts_backend === 'server') {
                <span class="field-hint">Carregar um modelo local pode levar até 2 minutos.</span>
              }
            </div>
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
  readonly aiModes = AI_MODES;
  readonly aiProviders = AI_PROVIDERS;
  readonly mode = computed(() => aiMode(this.bridge.settings().backend));
  readonly provider = computed(
    () => AI_PROVIDERS.find((p) => p.id === this.bridge.settings().backend) ?? AI_PROVIDERS[0]
  );
  /** External provider to go back to after trying another option. */
  private lastProvider?: string;
  readonly localServers = [
    { name: 'Ollama', url: 'http://localhost:11434/v1' },
    { name: 'LM Studio', url: 'http://localhost:1234/v1' },
    { name: 'llama.cpp', url: 'http://localhost:8080/v1' },
  ];
  readonly targetLanguages = TARGET_LANGUAGES;
  readonly ttsBackends = [
    { id: 'gemini', label: 'Gemini' },
    { id: 'server', label: 'Servidor local' },
  ];
  readonly voice: VoiceControl;
  readonly hasGeminiKey = computed(() => Boolean((this.bridge.settings().gemini_api_key || '').trim()));
  /** Only what decides the voice list: other settings change all the time (sliders). */
  private readonly voiceSource = computed(() => {
    const s = this.bridge.settings();
    return JSON.stringify([s.target_language, s.tts_backend, s.tts_base_url, s.tts_api_key]);
  });
  readonly voiceOptions = computed(() => {
    const s = this.bridge.settings();
    const isServer = s.tts_backend === 'server';
    return buildVoiceOptions(
      this.voice.voices(),
      voiceForEngine(s, s.tts_backend),
      isServer ? 'Automática' : undefined
    );
  });

  constructor(public bridge: BridgeService, destroyRef: DestroyRef) {
    this.voice = new VoiceControl(bridge, destroyRef);

    // Reload voices when target language, engine, address or API key changes.
    effect(() => {
      this.voiceSource();
      const { target_language, tts_backend } = untracked(this.bridge.settings);
      untracked(() => void this.voice.load(target_language, tts_backend));
    });
  }

  selectedVideoLanguage(): string {
    return normalizeVideoLanguage(this.bridge.settings().language) ?? '';
  }

  languageOptions() {
    return videoLanguageOptions(this.bridge.settings().language);
  }

  setVideoLanguage(value: string): void {
    this.bridge.set({ language: normalizeVideoLanguage(value) });
  }

  setTargetLanguage(language: string): void {
    const patch: Partial<Settings> = { target_language: language };
    if (shouldClearVoiceOnLanguageChange(this.bridge.settings().tts_backend)) {
      patch.tts_voice = '';
    }
    this.setVoiceSettings(patch);
  }

  /** Changing any TTS setting invalidates the previous voice test result. */
  setVoiceSettings(patch: Partial<Settings>): void {
    this.voice.clearTest();
    this.bridge.set(patch);
  }

  async testVoice(): Promise<void> {
    const s = this.bridge.settings();
    await this.voice.test(s.target_language, s.tts_backend, voiceForEngine(s, s.tts_backend));
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value.trim();
  }

  /** null = decided by the engine. */
  number(event: Event): number | null {
    return Number(this.value(event).replace(/\D/g, '')) || null;
  }

  setMode(mode: AiMode): void {
    const s = this.bridge.settings();
    if (this.mode() === 'external') this.lastProvider = s.backend;
    this.setAi({ backend: backendForMode(mode, s, this.lastProvider) });
  }

  setProvider(field: 'key' | 'model', value: string): void {
    this.setAi({ [this.provider()[field]]: value });
  }

  /** A previous test result says nothing about the new values. */
  setAi(patch: Partial<Settings>): void {
    const onlyModel = Object.keys(patch).every((key) => key.endsWith('_model'));
    this.check.update((c) => (onlyModel && c ? { ...c, ok: false, message: 'Teste de novo com este modelo.' } : null));
    if ('gemini_api_key' in patch) this.voice.clearTest();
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
