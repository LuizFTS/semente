import { CommonModule } from '@angular/common';
import { Component, ElementRef, EventEmitter, Input, Output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ProjectSummary } from '../../core/models/plan.models';
import { normalizeVideoLanguage, videoLanguageOptions } from '../../core/models/studio.models';
import { BridgeService } from '../../core/services/bridge.service';
import { AI_PROVIDERS } from '../../core/utils/ai-providers';
import { isUnfinished, projectNote } from '../../core/utils/projects';
import { queueNote } from '../../core/utils/queue';
import { IconComponent } from '../../shared/components/icon';
import { StepperComponent } from '../../shared/components/stepper';
import { TimeInputComponent } from '../../shared/components/time-input';
import { ToggleComponent } from '../../shared/components/toggle';

@Component({
  selector: 'app-source-view',
  standalone: true,
  imports: [CommonModule, FormsModule, IconComponent, ToggleComponent, StepperComponent, TimeInputComponent],
  template: `
    <div class="view-enter">
      <div class="page-head">
        <div>
          <h1 class="page-title">Origem</h1>
          <p class="page-subtitle">Escolha a pregação. Os cortes chegam prontos na aba Edição, para você conferir e renderizar.</p>
        </div>
        <button class="btn" (click)="bridge.openFolder(bridge.outputDir())">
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
              (focus)="$any($event.target).select()"
              (keydown.enter)="analyze.emit()"
              placeholder="https://www.youtube.com/watch?v=... ou C:\\videos\\pregacao.mp4" />
            <button class="btn" (click)="browseVideo.emit()">
              <app-icon name="folder" [size]="14" />
              Arquivo
            </button>
          </div>
        </div>
        <div class="field">
          <label class="field-label">Pasta dos vídeos prontos</label>
          <div class="input-group">
            <input
              type="text"
              class="mono"
              [value]="bridge.outputDir()"
              (change)="bridge.outputDir.set($any($event.target).value.trim())" />
            <button class="btn" (click)="bridge.pickOutputDir()">Escolher</button>
          </div>
          <span class="field-hint">Cada corte recebe o próprio título como nome. Nada é sobrescrito.</span>
        </div>
        <div class="field">
          <label class="field-label" for="source-language">Idioma do vídeo</label>
          <select
            id="source-language"
            [ngModel]="selectedVideoLanguage()"
            (ngModelChange)="setVideoLanguage($event)">
            @for (lang of languageOptions(); track lang.code) {
              <option [value]="lang.code">{{ lang.label }}</option>
            }
          </select>
          <span class="field-hint">O idioma errado prejudica a transcrição.</span>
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
            {{ bridge.settings().backend === 'none' ? 'Automático sem IA' : 'Automático com IA' }}
          </button>
          <button class="seg-btn" [class.active]="mode === 'manual'" (click)="modeChange.emit('manual')">
            <app-icon name="scissors" [size]="14" />
            Intervalo manual
          </button>
        </div>

        @if (mode === 'auto') {
          <div class="grid-3 view-enter">
            <div class="field">
              <label class="field-label">Nota mínima</label>
              <app-stepper
                [min]="0"
                [max]="10"
                [step]="0.5"
                [decimals]="1"
                [value]="bridge.settings().min_score"
                (valueChange)="bridge.set({ min_score: $event })" />
            </div>
            <div class="field">
              <label class="field-label">Duração a partir de</label>
              <app-stepper
                [min]="5"
                [max]="300"
                [step]="5"
                suffix="s"
                [value]="bridge.settings().min_seconds"
                (valueChange)="bridge.set({ min_seconds: $event })" />
            </div>
            <div class="field">
              <label class="field-label">Duração até</label>
              <app-stepper
                [min]="10"
                [max]="600"
                [step]="5"
                suffix="s"
                [value]="bridge.settings().max_seconds"
                (valueChange)="bridge.set({ max_seconds: $event })" />
            </div>
          </div>
          <span class="field-hint">
            A mensagem inteira é separada em trechos, e cada um recebe nota em
            {{ bridge.settings().backend === 'none' ? 'gancho, sentido completo, mensagem e clareza' : 'gancho, sentido completo, mensagem, impacto e clareza' }}.
            Todos que alcançam a nota mínima, sem nenhum critério abaixo de 7, viram proposta.
          </span>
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
          <button class="btn btn-cta btn-lg" [disabled]="!bridge.ready()" (click)="analyze.emit()">
            <app-icon name="sparkles" [size]="15" />
            {{ bridge.queueActive() ? 'Adicionar à fila' : 'Transcrever e analisar' }}
          </button>
        </div>
        <div class="pipeline-pills">
          <span>{{ bridge.settings().whisper_model }}</span>
          <span class="pill-sep">/</span>
          <span>{{ picker }}</span>
          <span class="pill-sep">/</span>
          <span>{{ bridge.settings().render_engine }}</span>
        </div>
      </div>

        @if (bridge.queue().length) {
          <section class="panel" style="margin-top: 22px">
            <div class="panel-head">
              <h2 class="panel-title">Fila</h2>
              <span class="panel-kicker tabular">{{ bridge.queue().length }}</span>
            </div>
            <span class="field-hint">Um vídeo é baixado enquanto outro é transcrito. Você pode editar e renderizar durante a fila.</span>
            @for (q of bridge.queue(); track q.id) {
              <div class="queue-row">
                <div class="queue-main">
                  <span class="project-title">{{ q.title }}</span>
                  <span class="field-hint tabular" [class.bad]="q.state === 'error'">{{ queueNote(q) }}</span>
                  @if (q.state === 'fetching' || q.state === 'analyzing') {
                    <div class="dock-track">
                      <div class="dock-fill" [class.indeterminate]="q.indeterminate" [style.width.%]="q.percent"></div>
                    </div>
                  }
                </div>
                @if (q.state === 'error') {
                  <button class="btn btn-sm" (click)="bridge.retryQueued(q.id)">Tentar de novo</button>
                }
                <button
                  class="btn btn-ghost btn-sm"
                  [title]="q.state === 'error' ? 'Tirar da fila' : 'Cancelar. Dá para continuar depois'"
                  [attr.aria-label]="(q.state === 'error' ? 'Tirar da fila: ' : 'Cancelar: ') + q.title"
                  (click)="bridge.removeQueued(q.id)">
                  <app-icon name="x" [size]="13" />
                </button>
              </div>
            }
          </section>
        }

        <section class="panel" style="margin-top: 22px">
          <div class="panel-head">
            <h2 class="panel-title">Projetos recentes</h2>
            <button class="btn btn-sm" title="Abre um arquivo .semente exportado" [disabled]="bridge.busy()" (click)="bridge.importProject()">
              Importar projeto
            </button>
          </div>
          @if (!bridge.projects().length) {
            <span class="field-hint">Cada vídeo analisado vira um projeto aqui, com o vídeo, a transcrição, os cortes e as suas edições.</span>
          }
          @for (p of bridge.projects(); track p.id) {
            <div class="project-row">
              @if (renaming() === p.id) {
                <input
                  #name
                  type="text"
                  class="project-name"
                  aria-label="Nome do projeto"
                  maxlength="200"
                  [value]="p.title"
                  (keydown.enter)="rename(p, name.value)"
                  (keydown.escape)="renaming.set('')"
                  (blur)="rename(p, name.value)" />
              } @else {
                <button class="project-open" [disabled]="bridge.busy() || queued(p) || (!p.available && !unfinished(p))" (click)="open(p)">
                  <span class="project-title">{{ p.title || p.original }}</span>
                  <span class="field-hint tabular">
                    {{ date(p) }} · {{ note(p, queued(p)) }}
                  </span>
                </button>
                <button
                  class="btn btn-ghost btn-sm"
                  title="Mudar o nome do projeto"
                  [attr.aria-label]="'Mudar o nome de ' + p.title"
                  (click)="startRename(p.id)">
                  <app-icon name="pencil" [size]="13" />
                </button>
              }
              @if (queued(p)) {
                <span class="tag">Na fila</span>
              } @else if (unfinished(p)) {
                <button class="btn btn-sm" title="Retoma a análise de onde parou" [disabled]="bridge.busy()" (click)="open(p)">Continuar</button>
              } @else if (p.available) {
                <button
                  class="btn btn-ghost btn-sm"
                  title="Salva o projeto inteiro em um arquivo, com o vídeo"
                  [disabled]="bridge.busy()"
                  (click)="bridge.exportProject(p)">
                  Exportar
                </button>
              }
              @if (queued(p)) {
                <!-- cancel it in the queue first -->
              } @else if (p.id !== bridge.projectId()) {
                <button
                  class="btn btn-ghost btn-sm"
                  [class.btn-danger]="removing() === p.id"
                  [title]="p.returns_to ? 'Apaga o projeto e devolve o vídeo para ' + p.returns_to : 'Apaga o projeto e o vídeo baixado'"
                  (click)="remove(p.id)">
                  <app-icon name="trash" [size]="13" />
                  {{ removing() === p.id ? 'Apagar mesmo?' : '' }}
                </button>
              } @else {
                <span class="tag">Aberto</span>
              }
            </div>
          }
        </section>
    </div>
  `,
})
export class SourceViewComponent {
  @Input() source = '';
  @Output() sourceChange = new EventEmitter<string>();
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

  @Output() browseVideo = new EventEmitter<void>();
  @Output() analyze = new EventEmitter<void>();
  /** The project that is already open was chosen again. */
  @Output() resume = new EventEmitter<void>();

  readonly removing = signal('');
  readonly renaming = signal('');
  readonly note = projectNote;
  readonly queueNote = queueNote;
  readonly unfinished = isUnfinished;

  constructor(
    public bridge: BridgeService,
    private host: ElementRef<HTMLElement>
  ) {}

  /** A finished project being analyzed again can still be opened. */
  queued(p: ProjectSummary): boolean {
    return isUnfinished(p) && this.bridge.queue().some((q) => q.project === p.id);
  }

  startRename(id: string): void {
    this.renaming.set(id);
    setTimeout(() => this.host.nativeElement.querySelector<HTMLInputElement>('.project-name')?.select());
  }

  /** Enter and leaving the field save; an empty name brings the title of the video back. */
  rename(p: ProjectSummary, name: string): void {
    if (this.renaming() !== p.id) return;
    this.renaming.set('');
    if (name.trim() !== p.title) void this.bridge.renameProject(p.id, name);
  }

  get picker(): string {
    const s = this.bridge.settings();
    const provider = AI_PROVIDERS.find((p) => p.id === s.backend);
    if (provider) return s[provider.model] || provider.label;
    return s.backend === 'openai' ? s.openai_model : 'sem IA';
  }

  selectedVideoLanguage(): string {
    return normalizeVideoLanguage(this.bridge.settings().language) ?? '';
  }

  languageOptions() {
    return videoLanguageOptions(this.bridge.settings().language);
  }

  setVideoLanguage(value: string): void {
    this.bridge.set({ language: normalizeVideoLanguage(value) });
  }

  date(p: ProjectSummary): string {
    return new Date(p.updated * 1000).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });
  }

  open(p: ProjectSummary): void {
    if (isUnfinished(p)) void this.bridge.continueProject(p);
    else if (p.id === this.bridge.projectId()) this.resume.emit();
    else void this.bridge.openProject(p.id);
  }

  remove(id: string): void {
    if (this.removing() !== id) {
      this.removing.set(id);
      return;
    }
    this.removing.set('');
    void this.bridge.deleteProject(id);
  }
}
