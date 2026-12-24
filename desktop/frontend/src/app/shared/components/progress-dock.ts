import { Component, EventEmitter, Input, Output } from '@angular/core';
import { LogEntry, ProgressEvent } from '../../core/models/studio.models';
import { IconComponent } from './icon';

@Component({
  selector: 'app-progress-dock',
  standalone: true,
  imports: [IconComponent],
  template: `
    <footer class="dock">
      <div class="dock-row">
        <div class="dock-left">
          <span class="status-dot" [class.ready]="!busy" [class.busy]="busy"></span>
          <span class="dock-status">{{ status }}</span>
        </div>
        <div class="dock-right">
          @if (progress.detail) {
            <span class="dock-detail tabular">{{ progress.detail }}</span>
          }
          <span class="dock-pct tabular">
            {{ progress.indeterminate ? '…' : progress.percent.toFixed(1) + '%' }}
          </span>
          @if (busy) {
            <button class="btn btn-danger btn-sm" (click)="cancel.emit()">
              <app-icon name="x" [size]="13" />
              Cancelar
            </button>
          }
          <button class="btn btn-ghost btn-sm" (click)="toggleLogs.emit()">
            <app-icon [name]="showLogs ? 'chevron-down' : 'chevron-up'" [size]="14" />
            Console
          </button>
          @if (showLogs && logs.length > 0) {
            <button class="btn btn-ghost btn-sm" (click)="clearLogs.emit()">Limpar</button>
          }
        </div>
      </div>

      <div class="dock-track">
        <div
          class="dock-fill"
          [class.indeterminate]="progress.indeterminate"
          [style.width.%]="progress.percent"></div>
      </div>

      <div class="dock-log-wrap" [class.open]="showLogs">
        <div class="dock-log-inner">
          <div class="dock-log selectable">
            @if (logs.length === 0) {
              <div style="color: var(--text-faint)">Aguardando eventos do engine…</div>
            } @else {
              @for (entry of logs; track $index) {
                <div [class.log-warn]="entry.level === 'warn'" [class.log-error]="entry.level === 'error'">
                  <span class="log-ts tabular">{{ entry.time }}</span>{{ entry.message }}
                </div>
              }
            }
          </div>
        </div>
      </div>
    </footer>
  `,
})
export class ProgressDockComponent {
  @Input() status = 'Pronto';
  @Input() busy = false;
  @Input() progress: ProgressEvent = { stage: '', percent: 0, detail: '', indeterminate: false };
  @Input() logs: LogEntry[] = [];
  @Input() showLogs = false;
  @Output() toggleLogs = new EventEmitter<void>();
  @Output() clearLogs = new EventEmitter<void>();
  @Output() cancel = new EventEmitter<void>();
}
