import { CommonModule } from '@angular/common';
import { Component, EventEmitter, OnInit, Output, computed, effect, signal, untracked } from '@angular/core';
import { CRITERIA, ClipItem } from '../../core/models/studio.models';
import { BridgeService } from '../../core/services/bridge.service';
import { formatTime, parseTime } from '../../core/utils/time';
import { IconComponent } from '../../shared/components/icon';
import { EditorService } from '../editor/editor.service';
import { joinTags, parseTags, tagsNote } from '../../core/utils/tags';
import { TimeInputComponent } from '../../shared/components/time-input';
import { ClipCardComponent } from './clip-card';
import { ClipPreviewComponent } from './clip-preview';

@Component({
  selector: 'app-proposals-view',
  standalone: true,
  imports: [
    CommonModule,
    IconComponent,
    TimeInputComponent,
    ClipCardComponent,
    ClipPreviewComponent,
  ],
  template: `
    <div class="view-enter">
      <div class="page-head">
        <div>
          <h1 class="page-title">Propostas</h1>
          <p class="page-subtitle tabular">
            Revise os trechos sugeridos e marque os que serão renderizados.
            @if (bridge.videoDuration() > 0) {
              Duração total: {{ fmt(bridge.videoDuration()) }}
            }
          </p>
        </div>
        <div class="action-buttons">
          <button class="btn btn-sm" (click)="toggleAll(true)">Marcar todos</button>
          <button class="btn btn-sm" (click)="toggleAll(false)">Limpar</button>
          <button class="btn btn-sm" (click)="addManual()">
            <app-icon name="plus" [size]="13" />
            Manual
          </button>
          <button
            class="btn btn-sm"
            title="Renderiza os marcados como estão, sem abrir a prévia"
            [disabled]="bridge.busy() || selected().length === 0"
            (click)="editor.render(selected())">
            Renderizar direto ({{ selected().length }})
          </button>
          <button class="btn btn-cta btn-sm" [disabled]="!editor.clip()" (click)="openEditor.emit()">
            <app-icon name="clapper" [size]="13" />
            Ver prévia e editar
          </button>
        </div>
      </div>

      @if (bridge.proposals().length === 0) {
        <div class="empty-state">
          <div class="empty-icon-wrap">
            <app-icon name="scissors" [size]="20" />
          </div>
          @if (bridge.others().length) {
            <div style="color: var(--text); font-weight: 500">Nenhum trecho chegou à nota mínima</div>
            <div class="field-hint">Os trechos avaliados estão abaixo. Adicione os que quiser aproveitar.</div>
          } @else {
            <div style="color: var(--text); font-weight: 500">Nenhum trecho listado</div>
            <div class="field-hint">Analise um vídeo em Origem ou adicione um corte manual acima.</div>
          }
        </div>
      } @else {
        <div class="proposals-layout">
          <div>
            @for (clip of bridge.proposals(); track clip.id; let i = $index) {
              <app-clip-card
                [clip]="clip"
                [index]="i"
                [active]="clip.id === editor.clipId()"
                [totalDuration]="bridge.videoDuration()"
                [startLabel]="fmt(clip.start)"
                [endLabel]="fmt(clip.end)"
                (select)="editor.open(clip.id)"
                (toggleSelected)="editor.updateClip(clip.id, { selected: !clip.selected })" />
            }
          </div>

          @if (editor.clip(); as clip) {
            <section class="panel" style="position: sticky; top: 0">
              <div class="panel-head">
                <h2 class="panel-title">Detalhes do trecho</h2>
                <button class="btn btn-danger btn-sm" (click)="editor.removeClip(clip.id)">
                  <app-icon name="trash" [size]="13" />
                  Remover
                </button>
              </div>
              <app-clip-preview
                [start]="clip.start"
                [end]="clip.end"
                [hasSource]="!!bridge.sourcePath()"
                [sourceVersion]="bridge.sourceVersion()"
                [segments]="bridge.transcriptSegments()" />
              <div class="field">
                <label class="field-label">Título</label>
                <input type="text" [value]="clip.title" (change)="edit({ title: value($event) })" />
              </div>
              <div class="grid-2">
                <div class="field">
                  <label class="field-label">Início</label>
                  <app-time-input
                    [value]="start()"
                    [clearable]="false"
                    (valueChange)="start.set($event)"
                    (focusout)="applyTimes()"
                    (keydown.enter)="applyTimes()" />
                </div>
                <div class="field">
                  <label class="field-label">Fim</label>
                  <app-time-input
                    [value]="end()"
                    [clearable]="false"
                    (valueChange)="end.set($event)"
                    (focusout)="applyTimes()"
                    (keydown.enter)="applyTimes()" />
                </div>
              </div>
              @if (grades().length) {
                <div class="field">
                  <label class="field-label">Nota {{ clip.score }} por critério</label>
                  @for (g of grades(); track g.key) {
                    <div class="grade-row" [title]="g.help">
                      <span>{{ g.label }}</span>
                      <span class="grade-bar"><span [style.width.%]="g.value * 10"></span></span>
                      <span class="tabular">{{ g.value }}</span>
                    </div>
                  }
                </div>
              }
              <div class="field">
                <label class="field-label">Motivo</label>
                <textarea rows="2" [value]="clip.reason" (change)="edit({ reason: value($event) })"></textarea>
              </div>
              <div class="field">
                <label class="field-label">Descrição</label>
                <textarea rows="2" [value]="clip.description" (change)="edit({ description: value($event) })"></textarea>
              </div>
              <div class="field">
                <label class="field-label">Hashtags</label>
                <textarea
                  rows="5"
                  class="mono"
                  placeholder="#pregacao, #palavradedeus, #shorts"
                  [value]="join(clip.hashtags)"
                  (change)="edit({ hashtags: tags(value($event)) })"></textarea>
                <span class="field-hint tabular">{{ note(clip.hashtags) }}</span>
              </div>
              <p class="field-hint">As mudanças são salvas automaticamente.</p>
            </section>
          }
        </div>
      }

      @if (bridge.others().length) {
        <section style="margin-top: 22px">
          <button class="btn btn-ghost btn-sm" [attr.aria-expanded]="showOthers()" (click)="toggled.set(!showOthers())">
            <app-icon [name]="showOthers() ? 'chevron-up' : 'chevron-down'" [size]="13" />
            Outros trechos avaliados ({{ bridge.others().length }})
          </button>
          @if (showOthers()) {
            <div style="margin-top: 10px">
              @for (clip of bridge.others(); track clip.id) {
                <app-clip-card
                  [clip]="clip"
                  [other]="true"
                  [totalDuration]="bridge.videoDuration()"
                  [startLabel]="fmt(clip.start)"
                  [endLabel]="fmt(clip.end)"
                  (toggleSelected)="promote(clip.id)" />
              }
            </div>
          }
        </section>
      }
    </div>
  `,
})
export class ProposalsViewComponent implements OnInit {
  @Output() openEditor = new EventEmitter<void>();

  readonly start = signal('');
  readonly end = signal('');
  readonly tags = parseTags;
  readonly join = joinTags;
  readonly note = tagsNote;
  readonly toggled = signal<boolean | null>(null);
  /** Open from the start only when there is nothing else to see. */
  readonly showOthers = computed(() => this.toggled() ?? this.bridge.proposals().length === 0);
  readonly grades = computed(() => {
    const criteria = this.editor.clip()?.criteria ?? {};
    return CRITERIA.filter((c) => c.key in criteria).map((c) => ({ ...c, value: criteria[c.key] }));
  });
  readonly selected = computed(() =>
    this.bridge
      .proposals()
      .filter((c) => c.selected)
      .map((c) => c.id)
  );

  constructor(
    public bridge: BridgeService,
    public editor: EditorService
  ) {
    effect(() => {
      const clip = this.editor.clip();
      if (!clip) return;
      untracked(() => {
        this.start.set(formatTime(clip.start));
        this.end.set(formatTime(clip.end));
      });
    });
  }

  ngOnInit(): void {
    const id = this.editor.clip()?.id ?? this.bridge.proposals()[0]?.id;
    if (id) this.editor.open(id);
  }

  fmt(sec: number): string {
    return formatTime(sec);
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value.trim();
  }

  edit(patch: Partial<ClipItem>): void {
    this.editor.updateClip(this.editor.clipId()!, { ...patch, edited: true });
  }

  promote(id: string): void {
    this.toggled.set(this.showOthers()); // keep the list open while adding
    this.bridge.promote(id);
    this.editor.open(id);
  }

  toggleAll(selected: boolean): void {
    this.bridge.updateClips((list) => list.map((c) => ({ ...c, selected })));
  }

  addManual(): void {
    const duration = this.bridge.videoDuration();
    this.editor.addClip(0, duration > 0 ? Math.min(30, duration) : 30, 'Trecho manual');
  }

  applyTimes(): void {
    const clip = this.editor.clip();
    if (!clip) return;
    // The fields show whole seconds: an untouched one keeps the exact edge it had.
    const read = (text: string, old: number): number => (text === formatTime(old) ? old : parseTime(text));
    try {
      const start = read(this.start(), clip.start);
      const end = read(this.end(), clip.end);
      if (start === clip.start && end === clip.end) return;
      if (end - start < 1) throw new Error('O fim deve ser pelo menos 1 segundo depois do início.');
      this.editor.retime(clip.id, start, end);
    } catch (err) {
      this.bridge.pushToast('err', (err as Error).message);
      this.start.set(formatTime(clip.start));
      this.end.set(formatTime(clip.end));
    }
  }
}
