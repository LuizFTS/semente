import { CommonModule } from '@angular/common';
import { Component, EventEmitter, Input, Output, computed, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ClipItem, TranscriptSegment } from '../../core/models/studio.models';
import { BridgeService } from '../../core/services/bridge.service';
import { formatTime } from '../../core/utils/time';
import { IconComponent } from '../../shared/components/icon';
import { ToggleComponent } from '../../shared/components/toggle';

@Component({
  selector: 'app-transcript-view',
  standalone: true,
  imports: [CommonModule, FormsModule, IconComponent, ToggleComponent],
  template: `
    <div class="view-enter">
      <div class="page-head">
        <div>
          <h1 class="page-title">Transcrição</h1>
          <p class="page-subtitle">
            Edite diretamente o texto para corrigir ortografia ou palavras faltantes nas legendas.
          </p>
        </div>
        <div class="action-buttons">
          @if (dirtyCount() > 0) {
            <span class="nav-badge tabular">{{ dirtyCount() }} alterada(s)</span>
            <button class="btn btn-sm" (click)="revert()">Desfazer</button>
            <button class="btn btn-cta btn-sm" (click)="save()">
              <app-icon name="check" [size]="13" />
              Salvar correções
            </button>
          }
          <button class="btn btn-sm" (click)="openFolder.emit()">
            <app-icon name="folder" [size]="14" />
            Abrir .txt
          </button>
        </div>
      </div>

      <section class="panel">
        <div class="input-group" style="margin-bottom: 12px">
          <div class="input-group" style="flex: 1">
            <app-icon name="search" [size]="15" style="color: var(--text-muted)" />
            <input
              type="text"
              [ngModel]="search()"
              (ngModelChange)="search.set($event)"
              placeholder="Filtrar por palavra ou versículo…" />
          </div>
          @if (activeClip) {
            <app-toggle
              [compact]="true"
              label="Apenas trecho selecionado"
              [checked]="filterToClip()"
              (checkedChange)="filterToClip.set($event)" />
          }
        </div>

        @if (visibleSegments().length === 0) {
          <div class="empty-state">
            <div class="empty-icon-wrap">
              <app-icon name="file-text" [size]="20" />
            </div>
            <div style="color: var(--text); font-weight: 500">Sem segmentos para exibir</div>
            <div class="field-hint">Analise um vídeo no Estúdio ou ajuste o filtro de busca acima.</div>
          </div>
        } @else {
          <div class="transcript-list">
            @for (seg of visibleSegments(); track seg.index) {
              <div class="tr-edit-row" [class.dirty]="seg.text !== seg.originalText">
                <span class="tr-time tabular">{{ fmt(seg.start) }}</span>
                <input
                  type="text"
                  class="tr-edit-input selectable"
                  [value]="seg.text"
                  (input)="onEdit(seg.index, $any($event.target).value)" />
                <button
                  type="button"
                  class="btn btn-ghost btn-sm"
                  title="Usar este tempo como início manual"
                  (click)="useAsManual.emit(seg)">
                  <app-icon name="scissors" [size]="13" />
                </button>
              </div>
            }
          </div>
          <div class="field-hint" style="margin-top: 10px">
            Quando a quantidade de palavras é mantida, os tempos originais ficam intactos. Ao adicionar ou remover palavras, o tempo é redistribuído no trecho.
          </div>
        }
      </section>
    </div>
  `,
})
export class TranscriptViewComponent {
  @Input() activeClip: ClipItem | null = null;
  @Output() openFolder = new EventEmitter<void>();
  @Output() useAsManual = new EventEmitter<TranscriptSegment>();

  readonly search = signal('');
  readonly filterToClip = signal(false);

  readonly dirtyCount = computed(
    () => this.bridge.transcriptSegments().filter((s) => s.text !== s.originalText).length
  );

  readonly visibleSegments = computed<TranscriptSegment[]>(() => {
    const q = this.search().trim().toLowerCase();
    const clip = this.filterToClip() ? this.activeClip : null;
    return this.bridge.transcriptSegments().filter((seg) => {
      if (clip && (seg.end <= clip.start || seg.start >= clip.end)) return false;
      if (q && !seg.text.toLowerCase().includes(q)) return false;
      return true;
    });
  });

  constructor(public bridge: BridgeService) {}

  fmt(sec: number): string {
    return formatTime(sec);
  }

  onEdit(index: number, newText: string): void {
    this.bridge.transcriptSegments.update((list) =>
      list.map((s) => (s.index === index ? { ...s, text: newText } : s))
    );
  }

  revert(): void {
    this.bridge.transcriptSegments.update((list) =>
      list.map((s) => ({ ...s, text: s.originalText }))
    );
  }

  async save(): Promise<void> {
    const edits = this.bridge
      .transcriptSegments()
      .filter((s) => s.text !== s.originalText)
      .map((s) => ({ index: s.index, text: s.text }));
    if (edits.length > 0) {
      await this.bridge.saveTranscriptEdits(edits);
    }
  }
}
