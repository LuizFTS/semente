import { CommonModule } from '@angular/common';
import { Component, EventEmitter, Input, Output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ClipItem } from '../../core/models/studio.models';
import { BridgeService } from '../../core/services/bridge.service';
import { formatTime, parseTime } from '../../core/utils/time';
import { IconComponent } from '../../shared/components/icon';
import { StepperComponent } from '../../shared/components/stepper';
import { TimeInputComponent } from '../../shared/components/time-input';
import { ClipCardComponent } from './clip-card';
import { ClipPreviewComponent } from './clip-preview';

@Component({
  selector: 'app-proposals-view',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    IconComponent,
    StepperComponent,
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
            Revise, ajuste as bordas e selecione os cortes para exportação.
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
            class="btn btn-cta btn-sm"
            [disabled]="bridge.busy() || selectedCount === 0"
            (click)="render.emit()">
            <app-icon name="play" [size]="12" />
            Renderizar ({{ selectedCount }})
          </button>
        </div>
      </div>

      @if (bridge.proposals().length === 0) {
        <div class="empty-state">
          <div class="empty-icon-wrap">
            <app-icon name="scissors" [size]="20" />
          </div>
          <div style="color: var(--text); font-weight: 500">Nenhum trecho listado</div>
          <div class="field-hint">Execute a análise no Estúdio ou adicione um corte manual acima.</div>
        </div>
      } @else {
        <div class="proposals-layout">
          <div>
            @for (clip of bridge.proposals(); track $index; let i = $index) {
              <app-clip-card
                [clip]="clip"
                [index]="i"
                [active]="selectedIdx === i"
                [totalDuration]="bridge.videoDuration()"
                [startLabel]="fmt(clip.start)"
                [endLabel]="fmt(clip.end)"
                (select)="selectClip(i)"
                (toggleSelected)="toggleOne(i)" />
            }
          </div>

          @if (selectedIdx !== null) {
            <section class="panel" style="position: sticky; top: 0">
              <div class="panel-head">
                <h2 class="panel-title">Inspector do trecho</h2>
                <button class="btn btn-danger btn-sm" (click)="removeSelected()">
                  <app-icon name="trash" [size]="13" />
                  Remover
                </button>
              </div>
              <app-clip-preview
                [start]="previewStart"
                [end]="previewEnd"
                [hasSource]="!!bridge.sourcePath()"
                [sourceVersion]="bridge.sourceVersion()"
                [segments]="bridge.transcriptSegments()" />
              <div class="field">
                <label class="field-label">Título</label>
                <input type="text" [(ngModel)]="editTitle" />
              </div>
              <div class="grid-3">
                <div class="field">
                  <label class="field-label">Início</label>
                  <app-time-input
                    [value]="editStart"
                    [clearable]="false"
                    (valueChange)="editStart = $event" />
                </div>
                <div class="field">
                  <label class="field-label">Fim</label>
                  <app-time-input
                    [value]="editEnd"
                    [clearable]="false"
                    (valueChange)="editEnd = $event" />
                </div>
                <div class="field">
                  <label class="field-label">Nota</label>
                  <app-stepper
                    [min]="0"
                    [max]="10"
                    [step]="1"
                    [value]="editScore ? +editScore : 0"
                    (valueChange)="editScore = '' + $event" />
                </div>
              </div>
              <div class="field">
                <label class="field-label">Motivo</label>
                <textarea rows="2" [(ngModel)]="editReason"></textarea>
              </div>
              <div class="field">
                <label class="field-label">Descrição</label>
                <textarea rows="2" [(ngModel)]="editDescription"></textarea>
              </div>
              <div class="field">
                <label class="field-label">Hashtags</label>
                <input type="text" class="mono" [(ngModel)]="editHashtags" placeholder="#pregacao #palavradedeus #shorts" />
              </div>
              <button class="btn btn-cta" style="width: 100%" (click)="applyEdit()">
                <app-icon name="check" [size]="14" />
                Aplicar alterações
              </button>
            </section>
          }
        </div>
      }
    </div>
  `,
})
export class ProposalsViewComponent {
  @Input() selectedIdx: number | null = null;
  @Output() selectedIdxChange = new EventEmitter<number | null>();
  @Input() selectedCount = 0;
  @Output() render = new EventEmitter<void>();

  editTitle = '';
  editStart = '';
  editEnd = '';
  editScore = '';
  editReason = '';
  editDescription = '';
  editHashtags = '';

  constructor(public bridge: BridgeService) {}

  ngOnInit(): void {
    const list = this.bridge.proposals();
    if (this.selectedIdx !== null && list[this.selectedIdx]) {
      this.loadEditor(list[this.selectedIdx]);
    } else if (list.length > 0) {
      this.selectClip(0);
    }
  }

  fmt(sec: number): string {
    return formatTime(sec);
  }

  get previewStart(): number {
    try {
      const parsed = parseTime(this.editStart);
      if (Number.isFinite(parsed) && parsed >= 0) return parsed;
    } catch {
      // Fall back to saved clip value while typing.
    }
    const list = this.bridge.proposals();
    return this.selectedIdx !== null && list[this.selectedIdx] ? list[this.selectedIdx].start : 0;
  }

  get previewEnd(): number {
    try {
      const parsed = parseTime(this.editEnd);
      if (Number.isFinite(parsed) && parsed > this.previewStart) return parsed;
    } catch {
      // Fall back to saved clip value while typing.
    }
    const list = this.bridge.proposals();
    return this.selectedIdx !== null && list[this.selectedIdx] ? list[this.selectedIdx].end : 0;
  }

  private loadEditor(c: ClipItem): void {
    this.editTitle = c.title;
    this.editStart = formatTime(c.start);
    this.editEnd = formatTime(c.end);
    this.editScore = c.score ? String(c.score) : '';
    this.editReason = c.reason;
    this.editDescription = c.description;
    this.editHashtags = c.hashtags.join(' ');
  }

  selectClip(idx: number): void {
    const list = this.bridge.proposals();
    if (idx < 0 || idx >= list.length) {
      this.selectedIdx = null;
      this.selectedIdxChange.emit(null);
      return;
    }
    this.selectedIdx = idx;
    this.selectedIdxChange.emit(idx);
    this.loadEditor(list[idx]);
  }

  toggleOne(idx: number): void {
    this.bridge.proposals.update((list) =>
      list.map((c, i) => (i === idx ? { ...c, selected: !c.selected } : c))
    );
  }

  toggleAll(val: boolean): void {
    this.bridge.proposals.update((list) => list.map((c) => ({ ...c, selected: val })));
  }

  addManual(): void {
    const dur = this.bridge.videoDuration();
    const item: ClipItem = {
      selected: true,
      start: 0,
      end: dur > 0 ? Math.min(30, dur) : 30,
      title: 'Trecho manual',
      reason: '',
      score: 0,
      description: '',
      hashtags: [],
    };
    this.bridge.proposals.update((list) => [...list, item]);
    this.selectClip(this.bridge.proposals().length - 1);
  }

  removeSelected(): void {
    if (this.selectedIdx === null) return;
    const idx = this.selectedIdx;
    this.bridge.proposals.update((list) => list.filter((_, i) => i !== idx));
    const len = this.bridge.proposals().length;
    if (len > 0) {
      this.selectClip(Math.min(idx, len - 1));
    } else {
      this.selectedIdx = null;
      this.selectedIdxChange.emit(null);
    }
  }

  applyEdit(): void {
    if (this.selectedIdx === null) return;
    const idx = this.selectedIdx;
    try {
      const start = parseTime(this.editStart);
      const end = parseTime(this.editEnd);
      if (end <= start) throw new Error('O fim deve ser maior que o início.');
      const score = this.editScore.trim() ? Number(this.editScore.replace(',', '.')) : 0;
      const tags = this.editHashtags
        .split(/\s+/)
        .map((t) => t.trim())
        .filter(Boolean)
        .map((t) => (t.startsWith('#') ? t : `#${t}`));
      this.bridge.proposals.update((list) =>
        list.map((c, i) =>
          i === idx
            ? {
                ...c,
                title: this.editTitle.trim(),
                start,
                end,
                score: Number.isFinite(score) ? score : 0,
                reason: this.editReason.trim(),
                description: this.editDescription.trim(),
                hashtags: tags,
              }
            : c
        )
      );
      this.bridge.pushToast('ok', 'Alterações salvas no trecho.');
    } catch (err) {
      this.bridge.pushToast('err', String(err));
    }
  }
}
