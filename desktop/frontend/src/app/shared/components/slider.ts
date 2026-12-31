import { Component, EventEmitter, Input, Output } from '@angular/core';

@Component({
  selector: 'app-slider',
  standalone: true,
  template: `
    <div class="ui-slider-wrap">
      <div class="ui-slider-head">
        <span class="ui-slider-label">{{ label }}</span>
        <span class="ui-slider-val tabular">{{ displayValue }}</span>
      </div>
      <input
        type="range"
        class="ui-slider"
        [min]="min"
        [max]="max"
        [step]="step"
        [value]="value"
        [attr.aria-valuetext]="text"
        (input)="onInput($event)" />
    </div>
  `,
})
export class SliderComponent {
  @Input({ required: true }) label!: string;
  @Input() value = 0;
  @Input() min = 0;
  @Input() max = 100;
  @Input() step = 1;
  @Input() suffix = '';
  @Input() decimals = 2;
  @Input() text: string | null = null;
  @Output() valueChange = new EventEmitter<number>();

  get displayValue(): string {
    return this.text ?? `${Number(this.value || 0).toFixed(this.decimals)}${this.suffix}`;
  }

  onInput(event: Event): void {
    const val = Number((event.target as HTMLInputElement).value);
    this.valueChange.emit(val);
  }
}
