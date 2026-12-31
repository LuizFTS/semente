import { Component, DestroyRef, ElementRef, computed, effect, signal, untracked } from '@angular/core';
import { CaptionWord, Sentence, Translation } from '../../core/models/plan.models';
import { TARGET_LANGUAGES } from '../../core/models/studio.models';
import { BridgeService } from '../../core/services/bridge.service';
import { formatClock } from '../../core/utils/time';
import { buildVoiceOptions } from '../../core/utils/voices';
import { IconComponent } from '../../shared/components/icon';
import { SliderComponent } from '../../shared/components/slider';
import { VoiceControl } from '../../shared/voice-control';
import { EditorService } from './editor.service';
import { SentenceStatus, emptyTranslation, sentenceStatus, sentenceWords, toOutput } from './plan-ops';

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
                [disabled]="voice.loading()"
                (change)="setVoice(value($event))">
                @for (v of voiceOptions(); track v.id) {
                  <option [value]="v.id" [selected]="v.id === tr().voice">{{ v.label }}</option>
                }
              </select>
            }
            <button
              type="button"
              class="btn btn-sm"
              [disabled]="voice.testing()"
              (click)="listen()">
              {{ voice.testing() ? 'Gerando…' : 'Ouvir' }}
            </button>
          </div>
          @if (voice.error()) {
            <span class="field-hint">{{ voice.error() }}</span>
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
                    (click)="editor.selectSentence(s)">
                    {{ clock }}
                  </button>
                  @if (splitting() === s.id) {
                    <span class="lang-source">
                      @for (w of wordsOf(s); track $index) {
                        @if ($first) {
                          {{ w.text }}
                        } @else {
                          <button
                            type="button"
                            class="lang-word"
                            [title]="'Começar a segunda frase em “' + w.text + '”'"
                            (click)="split(s, $index)">{{ w.text }}</button>
                        }
                      }
                    </span>
                  } @else {
                    <span class="lang-source">{{ s.source }}</span>
                  }
                </div>
                <textarea
                  rows="1"
                  class="lang-text selectable"
                  [value]="s.text"
                  [attr.aria-label]="'Tradução da frase em ' + clock"
                  (focus)="editor.selectSentence(s)"
                  (input)="grow($any($event.target))"
                  (keydown.enter)="$event.preventDefault(); $any($event.target).blur()"
                  (change)="editor.setSentence(s.id, $any($event.target).value)"></textarea>
                @if (splitting() === s.id) {
                  <p class="field-hint lang-split-hint">Clique, no original acima, na palavra em que começa a segunda frase.</p>
                }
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
                  <span class="lang-tools">
                    @if (splitting() === s.id) {
                      <button type="button" class="link" (click)="splitting.set('')">Cancelar</button>
                    } @else {
                      @if (wordsOf(s).length > 1) {
                        <button type="button" class="link" (click)="splitting.set(s.id)">Dividir</button>
                      }
                      @if (!$last) {
                        <button type="button" class="link" (click)="editor.joinSentence(s)">Juntar com a próxima</button>
                      }
                    }
                  </span>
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

  readonly voice: VoiceControl;
  /** Sentence waiting for the word where its second part begins. */
  readonly splitting = signal('');
  private destroyed = false;

  readonly tr = computed<Translation>(
    () => this.editor.plan()?.translation ?? emptyTranslation(this.bridge.settings().target_language)
  );
  readonly active = computed(() => this.tr().captions || this.tr().audio);
  // Separate signals: the translation changes with every sentence, these rarely do.
  readonly dubOn = computed(() => this.tr().audio);
  readonly language = computed(() => this.tr().language);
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

  readonly useVoiceInput = computed(() => this.voice.useTextInput());
  readonly voiceOptions = computed(() =>
    buildVoiceOptions(this.voice.voices(), this.tr().voice, !this.tr().voice ? 'Voz padrão' : undefined)
  );
  readonly testError = computed(() => {
    const res = this.voice.testResult();
    return res && !res.ok ? res.message : '';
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
    this.voice = new VoiceControl(bridge, destroyRef);
    destroyRef.onDestroy(() => {
      this.destroyed = true;
    });

    // Reload voices only while this tab is mounted with Dublado on.
    effect(() => {
      const dubOn = this.dubOn();
      const language = this.language();
      const engine = this.engine();
      if (!dubOn) {
        this.voice.cancelLoad();
        return;
      }
      untracked(() => void this.voice.load(language, engine));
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

  wordsOf(s: Sentence): CaptionWord[] {
    const plan = this.editor.plan();
    return plan ? sentenceWords(plan, s) : [];
  }

  split(s: Sentence, index: number): void {
    this.splitting.set('');
    this.editor.splitSentence(s, index);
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
    await this.voice.test(this.tr().language, this.engine(), this.tr().voice, () => {
      this.editor.playing.set(false);
    });
  }
}
