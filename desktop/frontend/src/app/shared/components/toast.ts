import { Component, EventEmitter, Input, Output } from '@angular/core';
import { IconComponent } from './icon';

export interface ToastItem {
  id: number;
  kind: 'ok' | 'err' | 'info';
  message: string;
}

@Component({
  selector: 'app-toast-stack',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="toast-stack">
      @for (t of items; track t.id) {
        <div class="toast" [class.ok]="t.kind === 'ok'" [class.err]="t.kind === 'err'">
          <span class="toast-ico">
            <app-icon [name]="t.kind === 'err' ? 'alert' : 'check-circle'" [size]="16" />
          </span>
          <span class="toast-msg">{{ t.message }}</span>
          <button class="toast-close" (click)="dismiss.emit(t.id)" aria-label="Fechar">
            <app-icon name="x" [size]="14" />
          </button>
        </div>
      }
    </div>
  `,
})
export class ToastStackComponent {
  @Input() items: ToastItem[] = [];
  @Output() dismiss = new EventEmitter<number>();
}
