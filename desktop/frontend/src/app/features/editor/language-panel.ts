import { Component, DestroyRef, ElementRef, computed, effect, signal, untracked } from '@angular/core';
import { Sentence, Translation } from '../../core/models/plan.models';
import { TARGET_LANGUAGES } from '../../core/models/studio.models';
import { BridgeService } from '../../core/services/bridge.service';
import { formatClock } from '../../core/utils/time';
import { IconComponent } from '../../shared/components/icon';
import { SliderComponent } from '../../shared/components/slider';
import { EditorService } from './editor.service';
import { SentenceStatus, emptyTranslation, sentenceStatus, toOutput } from './plan-ops';

const MUTE_DB = -41;

@Component({
  selector: 'app-language-panel',
  standalone: true,
  imports: [IconComponent, SliderComponent],
  template: `
    @if (editor.plan(); as plan) {
      <div class="field">
        <label class="field-label" for="lang-target">Traduzir para</label>
        <select
          id="lang-target"
          (change)="editor.setTranslation({ language: value($event) })">
          @for (lang of languages; track lang.code) {
            <option [value]="lang.code" [selected]="lang.code === tr().language">{{ lang.label }}</option>
          }
        </select>
      </div>

      <div class="field">
        <span class="field-label">Legendas</span>
        <div class="segmented" role="group" aria-label="Legendas">
          <button
            type="button"
            class="seg-btn"
            [class.active]="!tr().captions"
            (click)="editor.setTranslation({ captions: false })">
            Original
          </button>
          <button
            type="button"
            class="seg-btn"
            [class.active]="tr().captions"
            (click)="editor.setTranslation({ captions: true })">
            Traduzidas
          </button>
        </div>
      </div>

      <div class="field">
        <span class="field-label">Áudio</span>
        <div class="segmented" role="group" aria-label="Áudio">
          <button
            type="button"
            class="seg-btn"
            [class.active]="!tr().audio"
            (click)="editor.setTranslation({ audio: false })">
            Original
          </button>
          <button
            type="button"
            class="seg-btn"
            [class.active]="tr().audio"
            (click)="editor.setTranslation({ audio: true })">
            Dublado
          </button>
        </div>
      </div>

      @if (tr().audio) {
        <div class="field">
          <label class="field-label" for="lang-voice">Voz</label>
          <div class="lang-voice-row">
            @if (useVoiceInput()) {
              <input
                id="lang-voice"
                type="text"
                placeholder="Voz padrão"
                [value]="tr().voice"
                (change)="setVoice(value($event))" />
            } @else {
              <select
                id="lang-voice"
                [disabled]="voicesLoading()"
                (change)="setVoice(value($event))">
                @if (!tr().voice) {
                  <option value="" selected>Voz padrão</option>
                }
                @for (v of voiceOptions(); track v.id) {
                  <option [value]="v.id" [selected]="v.id === tr().voice">{{ v.label }}</option>
                }
              </select>
            }
            <button
              type="button"
              class="btn btn-sm"
              [disabled]="testingVoice()"
              (click)="listen()">
              {{ testingVoice() ? 'Gerando…' : 'Ouvir' }}
            </button>
          </div>
          @if (voicesError()) {
            <span class="field-hint">{{ voicesError() }}</span>
          }
          @if (testError()) {
            <span class="field-hint lang-error">{{ testError() }}</span>
          }
        </div>

        <app-slider
          label="Som original"
          [min]="muteDb"
          [max]="0"
          [step]="1"
          [decimals]="0"
          [value]="originalDbValue()"
          [text]="originalDbText()"
          (valueChange)="setOriginalDb($event)" />
      }

      <div class="lang-actions">
        <button
          type="button"
          class="btn btn-primary btn-sm wide"
          [disabled]="translateDisabled()"
          (click)="translate()">
          {{ tr().audio ? 'Traduzir e dublar' : 'Traduzir' }}
        </button>
        <button
          type="button"
          class="btn btn-sm wide"
          [disabled]="bridge.busy() || !plan.translation"
          (click)="editor.applyTranslationToSelected()">
          Usar nos cortes marcados
        </button>
      </div>

      @if (noAiBlocked()) {
        <div class="insp-warning lang-note">
          <app-icon name="alert" [size]="14" />
          <div>Traduzir precisa de uma IA. Escolha uma em Configurações.</div>
        </div>
      }
      @if (bridge.busy()) {
        <p class="field-hint">Trabalhando… acompanhe o progresso na barra abaixo.</p>
      }

      @if (active()) {
        @if (!dubForClip()) {
          <p class="field-hint lang-empty">Carregando frases…</p>
        } @else if (sentences().length === 0) {
          <p class="field-hint lang-empty">Nenhuma fala transcrita neste corte.</p>
        } @else {
          <div class="lang-list">
            @for (s of sentences(); track s.id) {
              @let st = statusOf(s);
              @let clock = outputClock(s);
              <div class="lang-row" [id]="'lang-' + s.id" [class.active]="s.id === current()">
                <div class="lang-row-head">
                  <button
                    type="button"
                    class="cap-time tabular"
                    title="Ir para esta frase"
                    (click)="editor.seek(s.start)">
                    {{ clock }}
                  </button>
                  <span class="lang-source">{{ s.source }}</span>
                </div>
                <textarea
                  rows="1"
                  class="lang-text selectable"
                  [value]="s.text"
                  [attr.aria-label]="'Tradução da frase em ' + clock"
                  (input)="grow($any($event.target))"
                  (keydown.enter)="$event.preventDefault(); $any($event.target).blur()"
                  (change)="editor.setSentence(s.id, $any($event.target).value)"></textarea>
                <div class="lang-status-row">
                  <span class="lang-status" [class.problem]="st.problem">
                    @if (st.problem) {
                      <app-icon name="alert" [size]="12" />
                    }
                    {{ st.label }}
                  </span>
                  @if (st.retranslate) {
                    <button
                      type="button"
                      class="link lang-retranslate"
                      (click)="editor.setSentence(s.id, '')">
                      Traduzir de novo
                    </button>
                  }
                </div>
              </div>
            }
          </div>
        }
      }
    }
  `,
})
export class LanguagePanelComponent {
  readonly languages = TARGET_LANGUAGES;
  readonly muteDb = MUTE_DB;

  readonly voices = signal<{ id: string; label: string }[]>([]);
  readonly voicesLoading = signal(false);
  readonly voicesError = signal('');
  readonly voicesLoaded = signal(false);
  readonly testingVoice = signal(false);
  readonly testError = signal('');

  private voiceReq = 0;
  private sample: HTMLAudioElement | null = null;
  private destroyed = false;

  readonly tr = computed<Translation>(
    () => this.editor.plan()?.translation ?? emptyTranslation(this.bridge.settings().target_language)
  );
  readonly active = computed(() => this.tr().captions || this.tr().audio);
  readonly engine = computed(() => this.tr().engine || this.bridge.settings().tts_backend);
  readonly dubForClip = computed(() => {
    const dub = this.editor.dub();
    const id = this.editor.clipId();
    return dub && id && dub.clip_id === id ? dub : null;
  });
  readonly sentences = computed(() => this.dubForClip()?.sentences ?? []);
  readonly current = computed(() => {
    const t = this.editor.playhead();
    return this.sentences().find((s) => t >= s.start && t < s.end)?.id ?? '';
  });

  readonly useVoiceInput = computed(
    () => !this.voicesLoading() && (Boolean(this.voicesError()) || (this.voicesLoaded() && this.voices().length === 0))
  );
  readonly voiceOptions = computed(() => {
    const list = this.voices();
    const stored = this.tr().voice;
    if (stored && !list.some((v) => v.id === stored)) {
      return [{ id: stored, label: stored }, ...list];
    }
    return list;
  });

  readonly originalDbValue = computed(() => {
    const db = this.tr().original_db;
    return db === null || db <= MUTE_DB ? MUTE_DB : Math.min(0, Math.round(db));
  });
  readonly originalDbText = computed(() => {
    const db = this.originalDbValue();
    return db <= MUTE_DB ? 'Mudo' : `${db} dB`;
  });

  readonly needsTranslation = computed(() => {
    const t = this.tr();
    if (!t.captions && !t.audio) return false;
    const dub = this.dubForClip();
    if (dub) {
      return dub.sentences.some((s) => {
        const st = dub.states[s.id]?.state ?? 'pending';
        return !s.text.trim() || st === 'pending' || (st === 'outdated' && !s.edited);
      });
    }
    return t.sentences.length === 0 || t.sentences.some((s) => !s.text.trim());
  });
  readonly noAiBlocked = computed(
    () => this.active() && this.bridge.settings().backend === 'none' && this.needsTranslation()
  );
  readonly translateDisabled = computed(
    () => this.bridge.busy() || !this.active() || this.noAiBlocked()
  );

  constructor(
    public bridge: BridgeService,
    public editor: EditorService,
    private host: ElementRef<HTMLElement>,
    destroyRef: DestroyRef
  ) {
    destroyRef.onDestroy(() => {
      this.destroyed = true;
      this.voiceReq++;
      this.stopSample();
    });

    // Reload voices only while this tab is mounted with Dublado on.
    effect(() => {
      const dubOn = this.tr().audio;
      const language = this.tr().language;
      const engine = this.engine();
      if (!dubOn) {
        this.voiceReq++;
        this.voicesLoading.set(false);
        this.voicesError.set('');
        return;
      }
      untracked(() => void this.loadVoices(language, engine));
    });

    // Follow playhead unless the user is typing in one of the sentence fields.
    effect(() => {
      const id = this.current();
      if (!id) return;
      if (this.host.nativeElement.querySelector('.lang-list:focus-within')) return;
      this.host.nativeElement.querySelector(`#lang-${id}`)?.scrollIntoView({ block: 'nearest' });
    });

    // Resize auto-growing textareas whenever the sentence list updates.
    effect(() => {
      this.sentences();
      queueMicrotask(() => {
        if (this.destroyed) return;
        this.host.nativeElement
          .querySelectorAll<HTMLTextAreaElement>('textarea.lang-text')
          .forEach((el) => this.grow(el));
      });
    });
  }

  outputClock(s: Sentence): string {
    const cuts = this.editor.plan()?.cuts;
    return formatClock(cuts ? toOutput(cuts, s.start) : s.start);
  }

  statusOf(s: Sentence): SentenceStatus {
    return sentenceStatus(s, this.dubForClip()?.states[s.id], this.tr().audio);
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement | HTMLSelectElement).value;
  }

  setVoice(voice: string): void {
    this.editor.setTranslation({ engine: this.engine(), voice });
  }

  setOriginalDb(value: number): void {
    this.editor.setTranslation({ original_db: value <= MUTE_DB ? null : value }, 'original_db');
  }

  translate(): void {
    const id = this.editor.clipId();
    if (id) void this.editor.translate([id]);
  }

  grow(el: HTMLTextAreaElement): void {
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`; // plus the borders
  }

  async listen(): Promise<void> {
    if (this.testingVoice()) return;
    this.testError.set('');
    this.stopSample();
    this.editor.playing.set(false);
    this.testingVoice.set(true);
    try {
      const res = await this.bridge.testVoice(this.tr().language, this.engine(), this.tr().voice);
      if (this.destroyed) return;
      if (!res.ok) {
        this.testError.set(res.message || 'Não foi possível gerar a amostra.');
        return;
      }
      if (!res.file) {
        this.testError.set('Nenhuma amostra foi retornada.');
        return;
      }
      const base = await this.bridge.ensureMediaBaseUrl();
      if (this.destroyed) return;
      const audio = new Audio(`${base}/cache/${res.file}`);
      this.sample = audio;
      this.editor.playing.set(false);
      await audio.play();
    } catch (err) {
      if (!this.destroyed) this.testError.set((err as Error).message);
    } finally {
      if (!this.destroyed) this.testingVoice.set(false);
    }
  }

  private stopSample(): void {
    if (!this.sample) return;
    this.sample.pause();
    this.sample.src = '';
    this.sample = null;
  }

  private async loadVoices(language: string, engine: string): Promise<void> {
    const req = ++this.voiceReq;
    this.voicesLoading.set(true);
    this.voicesError.set('');
    try {
      const list = await this.bridge.listVoices(language, engine);
      if (this.destroyed || req !== this.voiceReq) return;
      this.voices.set(Array.isArray(list) ? list : []);
      this.voicesLoaded.set(true);
    } catch (err) {
      if (this.destroyed || req !== this.voiceReq) return;
      this.voices.set([]);
      this.voicesLoaded.set(true);
      this.voicesError.set((err as Error).message);
    } finally {
      if (!this.destroyed && req === this.voiceReq) this.voicesLoading.set(false);
    }
  }
}
