import { Component, EventEmitter, Input, Output } from '@angular/core';
import { IconComponent } from './icon';

@Component({
  selector: 'app-stepper',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="ui-stepper">
      <button
        type="button"
        class="ui-step-btn"
        [disabled]="value <= min"
        aria-label="Diminuir"
        (click)="stepBy(-step)">
        <app-icon name="minus" [size]="13" [stroke]="2" />
      </button>
      <div class="ui-step-mid">
        <input
          type="text"
          inputmode="numeric"
          class="ui-step-input mono tabular"
          [value]="value"
          (keydown)="onKeyDown($event)"
          (blur)="onBlur($event)"
          (change)="onBlur($event)" />
        @if (suffix) {
          <span class="ui-step-unit">{{ suffix }}</span>
        }
      </div>
      <button
        type="button"
        class="ui-step-btn"
        [disabled]="value >= max"
        aria-label="Aumentar"
        (click)="stepBy(step)">
        <app-icon name="plus" [size]="13" [stroke]="2" />
      </button>
    </div>
  `,
})
export class StepperComponent {
  @Input() value = 0;
  @Input() min = 0;
  @Input() max = 9999;
  @Input() step = 1;
  @Input() suffix = '';
  @Input() decimals = 0;
  @Output() valueChange = new EventEmitter<number>();

  private clamp(n: number): number {
    return Math.max(this.min, Math.min(this.max, Number(n.toFixed(this.decimals))));
  }

  stepBy(delta: number): void {
    const next = this.clamp(Number(this.value || 0) + delta);
    this.value = next;
    this.valueChange.emit(next);
  }

  onKeyDown(event: KeyboardEvent): void {
    if (event.key === 'ArrowUp') {
      event.preventDefault();
      this.stepBy(this.step);
      return;
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      this.stepBy(-this.step);
      return;
    }
    const allowed = ['Backspace', 'Delete', 'Tab', 'Escape', 'Enter', 'ArrowLeft', 'ArrowRight', 'Home', 'End'];
    if (allowed.includes(event.key) || event.ctrlKey || event.metaKey) return;
    if (this.decimals && /^[.,]$/.test(event.key)) return;
    if (!/^\d$/.test(event.key)) {
      event.preventDefault();
    }
  }

  onBlur(event: Event): void {
    const el = event.target as HTMLInputElement;
    const raw = this.decimals ? el.value.replace(',', '.').replace(/[^\d.]/g, '') : el.value.replace(/\D/g, '');
    const parsed = raw ? Number(raw) || this.min : this.min;
    const next = this.clamp(parsed);
    el.value = String(next);
    if (next !== this.value) {
      this.value = next;
      this.valueChange.emit(next);
    }
  }
}
