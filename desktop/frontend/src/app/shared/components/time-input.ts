import { Component, EventEmitter, Input, Output } from '@angular/core';
import { IconComponent } from './icon';

@Component({
  selector: 'app-time-input',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="ui-time" [class.has-value]="!!value">
      <app-icon name="clock" [size]="14" class="ui-time-ico" />
      <input
        type="text"
        inputmode="numeric"
        maxlength="8"
        class="ui-time-field mono tabular"
        [placeholder]="placeholder"
        [value]="value"
        (keydown)="onKeyDown($event)"
        (input)="onInput($event)"
        (paste)="onPaste($event)"
        (blur)="onBlur()" />
      @if (clearable && value) {
        <button
          type="button"
          class="ui-time-clear"
          title="Limpar"
          aria-label="Limpar tempo"
          (click)="clear()">
          <app-icon name="x" [size]="12" />
        </button>
      }
    </div>
  `,
})
export class TimeInputComponent {
  @Input() value = '';
  @Input() placeholder = '00:00:00';
  @Input() clearable = true;
  @Output() valueChange = new EventEmitter<string>();

  private formatDigits(rawDigits: string): string {
    const d = rawDigits.replace(/\D/g, '').slice(0, 6);
    if (d.length <= 2) return d;
    if (d.length <= 4) return `${d.slice(0, 2)}:${d.slice(2)}`;
    return `${d.slice(0, 2)}:${d.slice(2, 4)}:${d.slice(4)}`;
  }

  onKeyDown(event: KeyboardEvent): void {
    const allowed = [
      'Backspace',
      'Delete',
      'Tab',
      'Escape',
      'Enter',
      'ArrowLeft',
      'ArrowRight',
      'Home',
      'End',
    ];
    if (allowed.includes(event.key) || event.ctrlKey || event.metaKey) {
      return;
    }
    if (!/^\d$/.test(event.key)) {
      event.preventDefault();
    }
  }

  onInput(event: Event): void {
    const input = event.target as HTMLInputElement;
    const formatted = this.formatDigits(input.value);
    input.value = formatted;
    this.value = formatted;
    this.valueChange.emit(formatted);
  }

  onPaste(event: ClipboardEvent): void {
    event.preventDefault();
    const text = event.clipboardData?.getData('text') || '';
    const trimmed = text.trim();
    let digits = '';
    if (trimmed.includes(':')) {
      const parts = trimmed.split(':').map((p) => p.replace(/\D/g, ''));
      if (parts.length === 2) {
        digits = `00${parts[0].padStart(2, '0')}${parts[1].slice(0, 2).padStart(2, '0')}`;
      } else if (parts.length >= 3) {
        digits =
          `${parts[0].padStart(2, '0').slice(-2)}` +
          `${parts[1].padStart(2, '0').slice(0, 2)}` +
          `${parts[2].padStart(2, '0').slice(0, 2)}`;
      }
    } else {
      digits = trimmed.replace(/\D/g, '').slice(0, 6);
    }
    const formatted = this.formatDigits(digits);
    const input = event.target as HTMLInputElement;
    input.value = formatted;
    this.value = formatted;
    this.valueChange.emit(formatted);
  }

  onBlur(): void {
    if (!this.value) return;
    const digits = this.value.replace(/\D/g, '');
    if (!digits) {
      this.clear();
      return;
    }
    // Right-pad missing digits? Actually left-pad for natural hh:mm:ss (e.g. "4500" -> "00:45:00").
    const padded = digits.padStart(6, '0').slice(-6);
    const formatted = `${padded.slice(0, 2)}:${padded.slice(2, 4)}:${padded.slice(4, 6)}`;
    if (formatted !== this.value) {
      this.value = formatted;
      this.valueChange.emit(formatted);
    }
  }

  clear(): void {
    this.value = '';
    this.valueChange.emit('');
  }
}
