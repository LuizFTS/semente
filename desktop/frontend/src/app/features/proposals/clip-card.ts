import { Component, EventEmitter, Input, Output } from '@angular/core';
import { CRITERIA, ClipItem } from '../../core/models/studio.models';
import { IconComponent } from '../../shared/components/icon';

@Component({
  selector: 'app-clip-card',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div
      class="clip-card"
      [class.active]="active" [class.other]="other"
      [style.animation-delay.ms]="index * 45"
      (click)="select.emit()">
      <div class="clip-head">
        @if (!other) {
        <button
          type="button"
          class="ui-check"
          [class.checked]="clip.selected"
          (click)="onToggle($event)"
          [attr.aria-label]="clip.selected ? 'Desmarcar trecho' : 'Marcar trecho'">
          @if (clip.selected) {
            <app-icon name="check" [size]="12" [stroke]="2.6" />
          }
        </button>
        }
        <div style="flex:1; min-width:0">
          <div class="clip-title">{{ clip.title || 'Trecho sem título' }}</div>
          <div class="clip-meta">
            @if (clip.score > 0) {
              <span class="tag score tabular">{{ clip.score }} / 10</span>
            }
            <span class="tag tabular">{{ startLabel }} — {{ endLabel }}</span>
            <span class="tag tabular">{{ durationLabel }}</span>
          </div>
        </div>
        @if (other) {
          <button type="button" class="btn btn-sm" (click)="onToggle($event)">
            <app-icon name="plus" [size]="12" />
            Adicionar
          </button>
        }
      </div>

      @if (totalDuration > 0) {
        <div class="clip-timeline" title="Posição do trecho dentro do vídeo">
          <span
            class="clip-timeline-seg"
            [style.left.%]="timelineLeft"
            [style.width.%]="timelineWidth"></span>
        </div>
      }

      @if (other && grades.length) {
        <div class="clip-grades tabular">
          @for (g of grades; track g.label) {
            <span [class.low]="g.value < 7">{{ g.label }} {{ g.value }}</span>
          }
        </div>
      }

      @if (clip.reason) {
        <p class="clip-reason">{{ clip.reason }}</p>
      }
    </div>
  `,
})
export class ClipCardComponent {
  @Input({ required: true }) clip!: ClipItem;
  @Input() index = 0;
  @Input() active = false;
  /** Below the minimum score: offers to add it instead of selecting it. */
  @Input() other = false;
  @Input() totalDuration = 0;
  @Input() startLabel = '';
  @Input() endLabel = '';
  @Output() select = new EventEmitter<void>();
  @Output() toggleSelected = new EventEmitter<void>();

  get grades(): { label: string; value: number }[] {
    return CRITERIA.filter((c) => c.key in this.clip.criteria).map((c) => ({ label: c.label, value: this.clip.criteria[c.key] }));
  }

  get durationLabel(): string {
    return `${Math.max(0, this.clip.end - this.clip.start).toFixed(1)}s`;
  }

  get timelineLeft(): number {
    if (this.totalDuration <= 0) return 0;
    return Math.max(0, Math.min(100, (this.clip.start / this.totalDuration) * 100));
  }

  get timelineWidth(): number {
    if (this.totalDuration <= 0) return 0;
    const pct = ((this.clip.end - this.clip.start) / this.totalDuration) * 100;
    return Math.max(2, Math.min(100 - this.timelineLeft, pct));
  }

  onToggle(event: Event): void {
    event.stopPropagation();
    this.toggleSelected.emit();
  }
}
