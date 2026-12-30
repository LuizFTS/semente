import { Component, Input } from '@angular/core';
import { BridgeService } from '../../core/services/bridge.service';
import { IconComponent } from './icon';

@Component({
  selector: 'app-titlebar',
  standalone: true,
  imports: [IconComponent],
  template: `
    <header class="titlebar" (dblclick)="toggleMax()">
      <div class="tb-left">
        <img class="tb-logo" src="logo.png" alt="Semente" />
        <span class="tb-brand">Semente</span>
        <span class="tb-sep">/</span>
        <span class="tb-crumb">{{ section }}</span>
      </div>

      <div class="tb-right">
        <div class="tb-status">
          <span class="status-dot" [class.ready]="ready && !busy" [class.busy]="busy"></span>
          <span>{{ encoder }}</span>
        </div>
        <button class="win-btn" title="Minimizar" (click)="minimise()">
          <app-icon name="minus" [size]="14" [stroke]="1.8" />
        </button>
        <button class="win-btn" title="Maximizar / Restaurar" (click)="toggleMax()">
          <app-icon name="square" [size]="11" [stroke]="1.8" />
        </button>
        <button class="win-btn close" title="Fechar" (click)="close()">
          <app-icon name="x" [size]="14" [stroke]="1.8" />
        </button>
      </div>
    </header>
  `,
})
export class TitlebarComponent {
  @Input() section = '';
  @Input() ready = false;
  @Input() busy = false;
  @Input() encoder = 'detectando';

  constructor(private bridge: BridgeService) {}

  private get rt(): Record<string, () => void> | undefined {
    return (window as unknown as { runtime?: Record<string, () => void> }).runtime;
  }

  minimise(): void {
    this.rt?.['WindowMinimise']?.();
  }

  toggleMax(): void {
    this.rt?.['WindowToggleMaximise']?.();
  }

  /** Nothing typed in the last instants is lost. */
  async close(): Promise<void> {
    await this.bridge.flushWork();
    this.rt?.['Quit']?.();
  }
}
