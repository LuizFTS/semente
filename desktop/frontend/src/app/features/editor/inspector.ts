import { Component, ElementRef, computed, effect, signal, untracked } from '@angular/core';
import { CaptionBlock } from '../../core/models/plan.models';
import { TARGET_LANGUAGES, newId } from '../../core/models/studio.models';
import { joinTags, parseTags, tagsNote } from '../../core/utils/tags';
import { BridgeService } from '../../core/services/bridge.service';
import { formatClock } from '../../core/utils/time';
import { CaptionStyleControlsComponent } from '../../shared/components/caption-style-controls';
import { GradeControlsComponent } from '../../shared/components/grade-controls';
import { IconComponent } from '../../shared/components/icon';
import { SliderComponent } from '../../shared/components/slider';
import { ToggleComponent } from '../../shared/components/toggle';
import { EditorService } from './editor.service';
import { LanguagePanelComponent } from './language-panel';
import { MAX_ZOOM, blockEnd, blockStart, blockText, blocksInClip, mergeWithNext, openWarnings, splitBlock, toOutput } from './plan-ops';

type Section = 'captions' | 'framing' | 'look' | 'language' | 'post';

@Component({
  selector: 'app-inspector',
  standalone: true,
  imports: [IconComponent, ToggleComponent, SliderComponent, CaptionStyleControlsComponent, GradeControlsComponent, LanguagePanelComponent],
  template: `
    <div class="insp-tabs" role="tablist">
      @for (s of sections; track s.id) {
        <button role="tab" [attr.aria-selected]="section() === s.id" [class.active]="section() === s.id" (click)="section.set(s.id)">
          {{ s.label }}
        </button>
      }
    </div>

    @if (editor.plan(); as plan) {
      <div class="insp-body">
        @switch (section()) {
          @case ('captions') {
            <app-toggle
              label="Mostrar legendas"
              [checked]="plan.captions_on"
              (checkedChange)="editor.change({ captions_on: $event })" />
            @if (plan.translation?.captions) {
              <div class="insp-warning">
                <app-icon name="alert" [size]="14" />
                <div>
                  <div>Este corte usa legendas traduzidas. Edite o texto na aba Idioma.</div>
                  <div class="action-buttons">
                    <button class="btn btn-sm" (click)="section.set('language')">Ir para Idioma</button>
                  </div>
                </div>
              </div>
            } @else {
              @if (blocks().length === 0) {
                <p class="field-hint">Nenhuma fala transcrita neste corte.</p>
              }
              <div class="cap-list" [class.off]="!plan.captions_on">
                @for (b of blocks(); track b.id) {
                  <div class="cap-row" [id]="'cap-' + b.id" [class.active]="b.id === current()" [class.hidden-block]="b.hidden">
                    <button class="cap-time tabular" title="Ir para esta legenda" (click)="editor.selectBlock(b)">
                      {{ outputClock(b) }}
                    </button>
                    <input
                      type="text"
                      class="selectable"
                      [value]="text(b)"
                      (focus)="editor.selectBlock(b)"
                      (keydown.enter)="$any($event.target).blur()"
                      (change)="editor.setBlockText(b, $any($event.target).value)" />
                    @if (editor.selectedBlock() === b.id) {
                      <div class="cap-actions">
                        <button class="btn btn-sm" [disabled]="b.words.length < 2" (click)="split(b)">Dividir</button>
                        <button class="btn btn-sm" [disabled]="$last" (click)="merge(b)">Juntar com a próxima</button>
                        <button class="btn btn-sm" (click)="toggleHidden(b)">{{ b.hidden ? 'Mostrar' : 'Ocultar' }}</button>
                      </div>
                    }
                  </div>
                }
              </div>
              @if (plan.captions_edited) {
                <button class="btn btn-sm wide" (click)="editor.redoCaptions()">
                  <app-icon name="refresh" [size]="12" />
                  Desfazer minhas mudanças e refazer da transcrição
                </button>
              }
            }
          }

          @case ('framing') {
            @for (w of warnings(plan); track w.start) {
              <div class="insp-warning">
                <app-icon name="alert" [size]="14" />
                <div>
                  <div>{{ w.message }}</div>
                  <div class="tabular muted">{{ clock(w.start) }} — {{ clock(w.end) }}</div>
                  <div class="action-buttons">
                    <button class="btn btn-sm" (click)="editor.seek(w.start)">Ver</button>
                    <button class="btn btn-sm" (click)="editor.removePart(w.start, w.end)">Remover este trecho</button>
                  </div>
                </div>
              </div>
            }
            <div class="segmented">
              <button class="seg-btn" [class.active]="plan.framing.mode === 'follow'" [disabled]="!plan.framing.keyframes.length" (click)="editor.setFraming({ mode: 'follow' })">
                Seguir o pregador
              </button>
              <button class="seg-btn" [class.active]="plan.framing.mode === 'fixed'" (click)="editor.fixFraming()">Posição fixa</button>
            </div>
            <p class="field-hint">
              Arraste o vídeo para reposicionar.
              {{ plan.framing.mode === 'fixed' ? 'A posição vale para o corte inteiro.' : 'A posição vale a partir do momento em que o vídeo está parado.' }}
            </p>
            <app-slider
              label="Aproximação"
              [min]="1"
              [max]="maxZoom"
              [step]="0.05"
              suffix="×"
              [value]="plan.framing.zoom"
              (valueChange)="editor.setFraming({ zoom: $event }, 'zoom')" />
            <app-toggle
              label="Zoom dinâmico sutil"
              hint="Aproximação contínua suave (1.0× → 1.06×)."
              [checked]="editor.dynamicZoom()"
              (checkedChange)="editor.setFraming({ dynamic_zoom: $event })" />
            @if (plan.framing.mode === 'follow' && manualKeys().length) {
              <div class="field-label" style="margin-top: 10px">Posições ajustadas por você</div>
              @for (k of manualKeys(); track k.t) {
                <div class="key-row">
                  <button class="cap-time tabular" (click)="editor.seek(k.t)">{{ clock(k.t) }}</button>
                  <button class="btn btn-ghost btn-sm" title="Remover esta posição" (click)="removeKey(k.t)">
                    <app-icon name="trash" [size]="12" />
                  </button>
                </div>
              }
            }
            <button class="btn btn-sm wide" [disabled]="!!editor.working()" (click)="editor.redoFraming()">
              <app-icon name="refresh" [size]="12" />
              Refazer enquadramento automático
            </button>
          }

          @case ('look') {
            <div class="field-label">Aplicar legenda e cor em</div>
            <div class="segmented">
              <button class="seg-btn" [class.active]="!own()" (click)="setScope(false)">Todos os cortes</button>
              <button class="seg-btn" [class.active]="own()" (click)="setScope(true)">Só este corte</button>
            </div>
            <h3 class="insp-title">Legendas</h3>
            <app-caption-style-controls [style]="editor.style()" (styleChange)="editor.setStyle($event)" />
            @if (editor.script()?.font_exact === false) {
              <p class="field-hint">
                Esta fonte é do sistema: a prévia mostra Anton no lugar. Use “Quadro exato” para conferir ou escolha o
                arquivo da fonte em “Procurar”.
              </p>
            }
            <h3 class="insp-title">Cor e luz</h3>
            <app-grade-controls [grade]="editor.grade()" (gradeChange)="editor.setGrade($event)" />
            <p class="field-hint">Nitidez e redução de ruído aparecem no “Quadro exato” e no vídeo final.</p>
            <h3 class="insp-title">Áudio deste corte</h3>
            <app-slider
              label="Volume"
              [min]="-20"
              [max]="12"
              [step]="0.5"
              [decimals]="1"
              suffix=" dB"
              [value]="plan.volume_db"
              (valueChange)="editor.change({ volume_db: $event }, 'volume')" />
            <app-toggle
              label="Normalizar volume"
              hint="Deixa a voz no nível usado pelas redes. Ouça o resultado em “Prova”."
              [checked]="plan.normalize_audio"
              (checkedChange)="editor.change({ normalize_audio: $event })" />
          }

          @case ('language') {
            <app-language-panel />
          }

          @case ('post') {
            @if (editor.clip(); as clip) {
              @if (activeTranslation(); as tr) {
                <p class="field-hint" style="margin-bottom: 10px">
                  Textos traduzidos para {{ languageLabel(tr.language) }}. O original volta quando a tradução é desligada.
                </p>
                <div class="field">
                  <label class="field-label">Título</label>
                  <input
                    type="text"
                    [placeholder]="clip.title"
                    [value]="tr.title"
                    (change)="editor.setTranslation({ title: value($event) }, 'post-title')" />
                  <span class="field-hint">
                    @if (!tr.title.trim()) {
                      Será preenchido ao traduzir.
                    }
                    Também dá nome ao arquivo do vídeo.
                  </span>
                </div>
                <div class="field">
                  <label class="field-label">Descrição</label>
                  <textarea
                    rows="4"
                    [value]="tr.description"
                    (change)="editor.setTranslation({ description: value($event) }, 'post-description')"></textarea>
                </div>
                <div class="field">
                  <label class="field-label">Hashtags</label>
                  <textarea
                    rows="5"
                    class="mono"
                    placeholder="#pregacao, #palavradedeus, #shorts"
                    [value]="join(tr.hashtags)"
                    (change)="editor.setTranslation({ hashtags: tags(value($event)) }, 'post-hashtags')"></textarea>
                  <span class="field-hint tabular">{{ note(tr.hashtags) }}</span>
                </div>
              } @else {
                <div class="field">
                  <label class="field-label">Título</label>
                  <input type="text" [value]="clip.title" (change)="editClip({ title: value($event) })" />
                  <span class="field-hint">Também dá nome ao arquivo do vídeo.</span>
                </div>
                <div class="field">
                  <label class="field-label">Descrição</label>
                  <textarea rows="4" [value]="clip.description" (change)="editClip({ description: value($event) })"></textarea>
                </div>
                <div class="field">
                  <label class="field-label">Hashtags</label>
                  <textarea
                    rows="5"
                    class="mono"
                    placeholder="#pregacao, #palavradedeus, #shorts"
                    [value]="join(clip.hashtags)"
                    (change)="editClip({ hashtags: tags(value($event)) })"></textarea>
                  <span class="field-hint tabular">{{ note(clip.hashtags) }}</span>
                </div>
              }
              @if (clip.reason) {
                <div class="field">
                  <label class="field-label">Por que este trecho</label>
                  <p class="field-hint">{{ clip.reason }}</p>
                </div>
              }
            }
          }
        }
      </div>
    }
  `,
})
export class InspectorComponent {
  readonly maxZoom = MAX_ZOOM;
  readonly sections: { id: Section; label: string }[] = [
    { id: 'captions', label: 'Legendas' },
    { id: 'framing', label: 'Quadro' },
    { id: 'look', label: 'Visual' },
    { id: 'language', label: 'Idioma' },
    { id: 'post', label: 'Publicação' },
  ];
  readonly section = signal<Section>('captions');
  readonly text = blockText;
  readonly warnings = openWarnings;
  readonly tags = parseTags;
  readonly join = joinTags;
  readonly note = tagsNote;
  readonly clock = (t: number): string => formatClock(t);

  readonly blocks = computed(() => {
    const plan = this.editor.plan();
    return plan ? blocksInClip(plan.captions, plan.cuts) : [];
  });
  /** Caption under the playhead. */
  readonly current = computed(() => {
    const t = this.editor.playhead();
    return this.blocks().find((b) => t >= blockStart(b) && t < blockEnd(b))?.id ?? '';
  });
  readonly manualKeys = computed(() => (this.editor.plan()?.framing.keyframes ?? []).filter((k) => k.origin === 'manual'));
  readonly own = computed(() => !!this.editor.plan()?.style);
  readonly activeTranslation = computed(() => {
    const t = this.editor.plan()?.translation;
    return t && (t.captions || t.audio) ? t : null;
  });

  constructor(
    public bridge: BridgeService,
    public editor: EditorService,
    host: ElementRef<HTMLElement>
  ) {
    effect(() => {
      const id = this.current();
      if (id) host.nativeElement.querySelector(`#cap-${id}`)?.scrollIntoView({ block: 'nearest' });
    });
    effect(() => {
      if (this.editor.selectedBlock()) {
        const translated = untracked(() => !!this.editor.plan()?.translation?.captions);
        this.section.set(translated ? 'language' : 'captions');
      }
    });
  }

  languageLabel(code: string): string {
    return TARGET_LANGUAGES.find((l) => l.code === code)?.label ?? code;
  }

  outputClock(b: CaptionBlock): string {
    return formatClock(toOutput(this.editor.plan()!.cuts, blockStart(b)));
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value.trim();
  }

  split(b: CaptionBlock): void {
    this.editor.changeBlocks((list) => splitBlock(list, b.id, newId()));
  }

  merge(b: CaptionBlock): void {
    this.editor.changeBlocks((list) => mergeWithNext(list, b.id));
  }

  toggleHidden(b: CaptionBlock): void {
    this.editor.changeBlocks((list) => list.map((x) => (x.id === b.id ? { ...x, hidden: !x.hidden } : x)));
  }

  removeKey(t: number): void {
    this.editor.change((p) => ({
      framing: { ...p.framing, keyframes: p.framing.keyframes.filter((k) => k.t !== t || k.origin !== 'manual') },
    }));
  }

  setScope(own: boolean): void {
    if (own === this.own()) return;
    const { subtitles, grade } = this.bridge.settings();
    this.editor.change({ style: own ? { ...subtitles } : null, grade: own ? { ...grade } : null });
  }

  editClip(patch: { title?: string; description?: string; hashtags?: string[] }): void {
    this.editor.updateClip(this.editor.clipId()!, { ...patch, edited: true });
  }
}
