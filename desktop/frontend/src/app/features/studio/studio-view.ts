import { CommonModule } from '@angular/common';
import { Component, EventEmitter, Input, Output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { BridgeService } from '../../core/services/bridge.service';
import { IconComponent } from '../../shared/components/icon';
import { StepperComponent } from '../../shared/components/stepper';
import { TimeInputComponent } from '../../shared/components/time-input';
import { ToggleComponent } from '../../shared/components/toggle';

@Component({
  selector: 'app-studio-view',
  standalone: true,
  imports: [CommonModule, FormsModule, IconComponent, ToggleComponent, StepperComponent, TimeInputComponent],
  template: `
    <div class="view-enter">
      <div class="page-head">
        <div>
          <h1 class="page-title">Estúdio de Cortes</h1>
          <p class="page-subtitle">Prepare pregações e vídeos longos para Shorts verticais com legendas animadas.</p>
        </div>
        <button class="btn" (click)="openOutput.emit()">
          <app-icon name="folder" [size]="15" />
          Abrir saída
        </button>
      </div>

      <section class="panel">
        <div class="panel-head">
          <h2 class="panel-title">Origem e destino</h2>
          <span class="panel-kicker">Entrada</span>
        </div>
        <div class="field">
          <label class="field-label">URL do YouTube ou arquivo local</label>
          <div class="input-group">
            <input
              type="text"
              class="mono"
              [ngModel]="source"
              (ngModelChange)="sourceChange.emit($event)"
              placeholder="https://www.youtube.com/watch?v=... ou C:\\videos\\pregacao.mp4" />
            <button class="btn" (click)="browseVideo.emit()">
              <app-icon name="folder" [size]="14" />
              Arquivo
            </button>
          </div>
        </div>
        <div class="field">
          <label class="field-label">Arquivo de saída</label>
          <div class="input-group">
            <input
              type="text"
              class="mono"
              [ngModel]="output"
              (ngModelChange)="outputChange.emit($event)" />
            <button class="btn" (click)="browseOutput.emit()">Destino</button>
          </div>
          <span class="field-hint">Com múltiplos cortes, os arquivos são numerados automaticamente (_1, _2…).</span>
        </div>
      </section>

      <section class="panel">
        <div class="panel-head" style="margin-bottom: 10px">
          <h2 class="panel-title">
            <app-icon name="clock" [size]="15" />
            Período da mensagem
          </h2>
          <app-toggle
            [compact]="true"
            [label]="rangeEnabled ? 'Ativo' : 'Vídeo inteiro'"
            [checked]="rangeEnabled"
            (checkedChange)="rangeEnabledChange.emit($event)" />
        </div>

        @if (rangeEnabled) {
          <div class="grid-2 view-enter">
            <div class="field">
              <label class="field-label">Início (hh:mm:ss)</label>
              <app-time-input
                [value]="rangeStart"
                (valueChange)="rangeStartChange.emit($event)"
                placeholder="00:45:00" />
            </div>
            <div class="field">
              <label class="field-label">Fim (hh:mm:ss — vazio = até o final)</label>
              <app-time-input
                [value]="rangeEnd"
                (valueChange)="rangeEndChange.emit($event)"
                placeholder="01:35:00" />
            </div>
          </div>
          <span class="field-hint">
            Somente o áudio desse intervalo é transcrito e analisado. Os tempos permanecem alinhados ao vídeo original.
          </span>
        } @else {
          <span class="field-hint">
            Ideal para cultos longos: ative acima para limitar a transcrição apenas ao horário da pregação.
          </span>
        }
      </section>

      <section class="panel">
        <div class="panel-head">
          <h2 class="panel-title">Seleção de trechos</h2>
        </div>

        <div class="segmented">
          <button class="seg-btn" [class.active]="mode === 'auto'" (click)="modeChange.emit('auto')">
            <app-icon name="sparkles" [size]="14" />
            Automático com IA
          </button>
          <button class="seg-btn" [class.active]="mode === 'manual'" (click)="modeChange.emit('manual')">
            <app-icon name="scissors" [size]="14" />
            Intervalo manual
          </button>
        </div>

        @if (mode === 'auto') {
          <div class="grid-3 view-enter">
            <div class="field">
              <label class="field-label">Quantidade</label>
              <app-stepper
                [min]="1"
                [max]="20"
                [step]="1"
                [value]="bridge.settings().count"
                (valueChange)="bridge.settings().count = $event" />
            </div>
            <div class="field">
              <label class="field-label">Mínimo</label>
              <app-stepper
                [min]="5"
                [max]="300"
                [step]="5"
                suffix="s"
                [value]="bridge.settings().min_seconds"
                (valueChange)="bridge.settings().min_seconds = $event" />
            </div>
            <div class="field">
              <label class="field-label">Máximo</label>
              <app-stepper
                [min]="10"
                [max]="600"
                [step]="5"
                suffix="s"
                [value]="bridge.settings().max_seconds"
                (valueChange)="bridge.settings().max_seconds = $event" />
            </div>
          </div>
        } @else {
          <div class="grid-2 view-enter">
            <div class="field">
              <label class="field-label">Início (hh:mm:ss)</label>
              <app-time-input
                [value]="manualStart"
                (valueChange)="manualStartChange.emit($event)"
                placeholder="00:02:00" />
            </div>
            <div class="field">
              <label class="field-label">Fim (hh:mm:ss)</label>
              <app-time-input
                [value]="manualEnd"
                (valueChange)="manualEndChange.emit($event)"
                placeholder="00:02:45" />
            </div>
          </div>
        }
      </section>

      <div class="action-strip">
        <div class="action-buttons">
          <button class="btn btn-cta btn-lg" [disabled]="bridge.busy()" (click)="analyze.emit()">
            <app-icon name="sparkles" [size]="15" />
            Transcrever e analisar
          </button>
          <button
            class="btn btn-accent btn-lg"
            [disabled]="bridge.busy() || selectedCount === 0"
            (click)="render.emit()">
            <app-icon name="play" [size]="14" />
            Renderizar {{ selectedCount > 0 ? '(' + selectedCount + ')' : '' }}
          </button>
        </div>
        <div class="pipeline-pills">
          <span>{{ bridge.settings().whisper_model }}</span>
          <span class="pill-sep">/</span>
          <span>{{ bridge.settings().backend === 'gemini' ? bridge.settings().gemini_model : bridge.settings().openai_model }}</span>
          <span class="pill-sep">/</span>
          <span>{{ bridge.settings().render_engine }}</span>
        </div>
      </div>
    </div>
  `,
})
export class StudioViewComponent {
  @Input() source = '';
  @Output() sourceChange = new EventEmitter<string>();
  @Input() output = '';
  @Output() outputChange = new EventEmitter<string>();
  @Input() rangeEnabled = false;
  @Output() rangeEnabledChange = new EventEmitter<boolean>();
  @Input() rangeStart = '';
  @Output() rangeStartChange = new EventEmitter<string>();
  @Input() rangeEnd = '';
  @Output() rangeEndChange = new EventEmitter<string>();
  @Input() mode: 'auto' | 'manual' = 'auto';
  @Output() modeChange = new EventEmitter<'auto' | 'manual'>();
  @Input() manualStart = '';
  @Output() manualStartChange = new EventEmitter<string>();
  @Input() manualEnd = '';
  @Output() manualEndChange = new EventEmitter<string>();
  @Input() selectedCount = 0;

  @Output() browseVideo = new EventEmitter<void>();
  @Output() browseOutput = new EventEmitter<void>();
  @Output() openOutput = new EventEmitter<void>();
  @Output() analyze = new EventEmitter<void>();
  @Output() render = new EventEmitter<void>();

  constructor(public bridge: BridgeService) {}
}
