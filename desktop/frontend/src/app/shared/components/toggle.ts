import { Component, EventEmitter, Input, Output } from '@angular/core';

@Component({
  selector: 'app-toggle',
  standalone: true,
  template: `
    <div
      class="ui-toggle"
      [class.compact]="compact"
      role="switch"
      [attr.aria-checked]="checked"
      (click)="toggle()">
      @if (label) {
        <div class="ui-toggle-text">
          <span>{{ label }}</span>
          @if (hint) {
            <span class="ui-toggle-sub">{{ hint }}</span>
          }
        </div>
      }
      <span class="ui-switch" [class.on]="checked">
        <span class="ui-thumb"></span>
      </span>
    </div>
  `,
})
export class ToggleComponent {
  @Input() checked = false;
  @Input() label = '';
  @Input() hint = '';
  @Input() compact = false;
  @Output() checkedChange = new EventEmitter<boolean>();

  toggle(): void {
    this.checkedChange.emit(!this.checked);
  }
}
