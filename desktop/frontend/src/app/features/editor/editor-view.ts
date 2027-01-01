import { Component, HostListener, OnInit, computed, signal, viewChild } from '@angular/core';
import { ClipItem } from '../../core/models/studio.models';
import { BridgeService } from '../../core/services/bridge.service';
import { formatClock } from '../../core/utils/time';
import { IconComponent } from '../../shared/components/icon';
import { StepperComponent } from '../../shared/components/stepper';
import { EditorService } from './editor.service';
import { InspectorComponent } from './inspector';
import { clamp, clipEnd, clipStart, cutsDuration, openWarnings, toOutput } from './plan-ops';
import { PreviewStageComponent } from './preview-stage';
import { TimelineComponent } from './timeline';

@Component({
  selector: 'app-editor-view',
  standalone: true,
  imports: [IconComponent, StepperComponent, PreviewStageComponent, TimelineComponent, InspectorComponent],
  template: `
    @if (bridge.proposals().length === 0) {
      <div class="empty-state" style="margin: 26px 32px">
        <div class="empty-icon-wrap"><app-icon name="clapper" [size]="20" /></div>
        <div style="color: var(--text); font-weight: 500">Nenhum corte para editar</div>
        <div class="field-hint">Analise um vídeo em Origem ou abra um projeto recente.</div>
      </div>
    } @else {
      <div class="editor">
        <header class="ed-head">
          <div class="ed-title">
            <strong>{{ editor.clip()?.title || 'Trecho sem título' }}</strong>
            <span class="muted">
              {{ saveLabel() }}
              @if (editor.working()) {
                · {{ editor.working() }}
              }
            </span>
          </div>
          <div class="action-buttons">
            <button class="btn btn-ghost btn-sm" title="Desfazer (Ctrl+Z)" [disabled]="!editor.canUndo()" (click)="editor.undo()">
              <app-icon name="undo" [size]="14" />
            </button>
            <button class="btn btn-ghost btn-sm" title="Refazer (Ctrl+Y)" [disabled]="!editor.canRedo()" (click)="editor.redo()">
              <app-icon name="redo" [size]="14" />
            </button>
            <button
              class="btn btn-sm"
              [title]="'Tira os silêncios a partir de ' + pauseMs('pause_min') + ' ms entre as falas'"
              [disabled]="!editor.plan() || !!editor.working()"
              (click)="editor.removePauses()">
              <app-icon name="scissors" [size]="13" />
              Remover pausas
            </button>
            <div class="ed-pop-wrap">
              <button
                class="btn btn-ghost btn-sm"
                title="Ajustar o que conta como pausa"
                aria-label="Ajustar o que conta como pausa"
                [attr.aria-expanded]="pauseOptions()"
                [class.on]="pauseOptions()"
                (click)="pauseOptions.set(!pauseOptions())">
                <app-icon name="sliders" [size]="13" />
              </button>
              @if (pauseOptions()) {
                <div class="ed-pop">
                  <label class="field-label">Remover pausas a partir de</label>
                  <app-stepper [value]="pauseMs('pause_min')" [min]="100" [max]="10000" [step]="50" suffix="ms" (valueChange)="setPause('pause_min', $event)" />
                  <label class="field-label">Deixar em cada uma</label>
                  <app-stepper [value]="pauseMs('pause_keep')" [min]="0" [max]="5000" [step]="10" suffix="ms" (valueChange)="setPause('pause_keep', $event)" />
                </div>
              }
            </div>
            @if (selected().length > 1) {
              <button
                class="btn btn-sm"
                title="Tira os silêncios longos de todos os cortes marcados. Dá para desfazer em cada corte"
                [disabled]="!!editor.working()"
                (click)="editor.removePausesFromSelected()">
                Pausas dos {{ selected().length }} marcados
              </button>
            }
            @if (selected().length > 1 || !editor.clip()?.selected) {
              <button class="btn btn-sm" [disabled]="bridge.busy() || !editor.clip()" (click)="editor.render([editor.clipId()!])">
                Renderizar só este
              </button>
            }
            <button class="btn btn-cta" [disabled]="bridge.busy() || !selected().length" (click)="editor.render(selected())">
              <app-icon name="play" [size]="13" />
              {{ selected().length > 1 ? 'Renderizar ' + selected().length + ' cortes' : 'Renderizar' }}
            </button>
          </div>
        </header>

        <aside class="ed-clips">
          @for (clip of bridge.proposals(); track clip.id; let i = $index) {
            <div class="ed-clip" [class.active]="clip.id === editor.clipId()" (click)="editor.open(clip.id)">
              <button
                type="button"
                class="ui-check"
                [class.checked]="clip.selected"
                [title]="clip.selected ? 'Não renderizar' : 'Renderizar'"
                (click)="$event.stopPropagation(); editor.updateClip(clip.id, { selected: !clip.selected })">
                @if (clip.selected) {
                  <app-icon name="check" [size]="12" [stroke]="2.6" />
                }
              </button>
              <div class="ed-clip-text">
                <div class="ed-clip-title">{{ clip.title || 'Trecho ' + (i + 1) }}</div>
                <div class="ed-clip-meta tabular">
                  {{ clock(length(clip)) }}
                  @if (editor.planning().has(clip.id)) {
                    <span>· preparando…</span>
                  } @else if (editor.failed()[clip.id]) {
                    <span class="bad">· falhou</span>
                  } @else if (needsReview(clip.id)) {
                    <span class="warn" title="O pregador pode sair do quadro">· revisar quadro</span>
                  }
                </div>
                @if (clip.rendered) {
                  <button class="ed-clip-done" (click)="$event.stopPropagation(); bridge.openFolder(clip.rendered)">
                    <app-icon name="check-circle" [size]="12" />
                    Abrir vídeo na pasta
                  </button>
                }
              </div>
            </div>
          }
        </aside>

        <section class="ed-stage">
          <div class="ed-stage-area"><app-preview-stage #stage /></div>
          <div class="ed-player">
            <button class="btn btn-ghost btn-sm" title="Voltar ao início (Home)" (click)="toStart()">
              <app-icon name="skip-back" [size]="14" />
            </button>
            <button class="btn ed-play" title="Reproduzir ou pausar (Espaço)" [disabled]="!editor.plan()" (click)="stage.toggle()">
              <app-icon [name]="editor.playing() ? 'pause' : 'play'" [size]="14" />
            </button>
            <button class="btn btn-ghost btn-sm" title="Ouvir o final" (click)="playEnding()">
              <app-icon name="skip-forward" [size]="14" />
            </button>
            <span class="ed-clock tabular">{{ clock(position()) }} / {{ clock(editor.duration()) }}</span>
            <button class="btn btn-ghost btn-sm" [title]="stage.muted() ? 'Ativar som' : 'Silenciar'" (click)="stage.muted.set(!stage.muted())">
              <app-icon [name]="stage.muted() ? 'volume-x' : 'volume'" [size]="14" />
            </button>
            <button class="btn btn-ghost btn-sm" [class.on]="stage.guides()" title="Mostrar a área coberta pelos botões do Shorts" (click)="stage.guides.set(!stage.guides())">
              <app-icon name="frame" [size]="14" />
            </button>
            <span class="ed-spacer"></span>
            <button class="btn btn-sm" title="Gera este quadro como no vídeo final" [disabled]="!editor.plan() || !!editor.working()" (click)="stage.show('plan_frame')">
              Quadro exato
            </button>
            <button class="btn btn-sm" title="Renderiza uma versão rápida e leve do corte inteiro" [disabled]="!editor.plan() || !!editor.working()" (click)="stage.show('plan_proof')">
              Prova
            </button>
          </div>
        </section>

        <aside class="ed-inspector"><app-inspector /></aside>
        <section class="ed-timeline"><app-timeline /></section>
      </div>
    }
  `,
})
export class EditorViewComponent implements OnInit {
  readonly stage = viewChild<PreviewStageComponent>('stage');
  readonly selected = computed(() =>
    this.bridge
      .proposals()
      .filter((c) => c.selected)
      .map((c) => c.id)
  );
  readonly position = computed(() => toOutput(this.editor.plan()?.cuts ?? [], this.editor.playhead()));
  readonly saveLabel = computed(
    () => ({ saved: 'Tudo salvo', saving: 'Salvando…', error: 'Não foi possível salvar' })[this.bridge.saveState()]
  );
  readonly clock = (t: number): string => formatClock(t);
  readonly pauseOptions = signal(false);

  constructor(
    public bridge: BridgeService,
    public editor: EditorService
  ) {}

  ngOnInit(): void {
    const id = this.editor.clip()?.id ?? this.bridge.proposals()[0]?.id;
    if (id) this.editor.open(id);
  }

  length(clip: ClipItem): number {
    const cuts = this.bridge.plans()[clip.id]?.cuts;
    return cuts ? cutsDuration(cuts) : clip.end - clip.start;
  }

  needsReview(id: string): boolean {
    const plan = this.bridge.plans()[id];
    return !!plan && openWarnings(plan).length > 0;
  }

  pauseMs(key: 'pause_min' | 'pause_keep'): number {
    return Math.round(this.bridge.settings()[key] * 1000);
  }

  setPause(key: 'pause_min' | 'pause_keep', value: number): void {
    this.bridge.set({ [key]: value / 1000 });
  }

  toStart(): void {
    const plan = this.editor.plan();
    if (plan) this.editor.seek(clipStart(plan.cuts), this.editor.playing());
  }

  playEnding(): void {
    const plan = this.editor.plan();
    if (plan) this.editor.seek(Math.max(clipStart(plan.cuts), clipEnd(plan.cuts) - 4), true);
  }

  @HostListener('document:keydown', ['$event'])
  onKey(event: KeyboardEvent): void {
    const target = event.target as HTMLElement;
    if (target.matches('input:not([type=range]), textarea, select')) return;
    const plan = this.editor.plan();
    const stage = this.stage();
    if (!plan || !stage) return;
    const key = event.key.toLowerCase();
    const t = this.editor.playhead();
    const step = (by: number): void => {
      this.editor.playing.set(false);
      this.editor.seek(clamp(t + by, clipStart(plan.cuts), clipEnd(plan.cuts) - 0.02));
    };
    if (event.ctrlKey || event.metaKey) {
      if (key === 'z' && !event.shiftKey) this.editor.undo();
      else if (key === 'y' || key === 'z') this.editor.redo();
      else if (key === 'arrowleft') step(-0.001);
      else if (key === 'arrowright') step(0.001);
      else return;
    } else if (key === ' ') stage.toggle();
    else if (key === 'i') this.editor.trim('start', t, true);
    else if (key === 'o') this.editor.trim('end', t, true);
    else if (key === 'home') this.toStart();
    else if (key === 'arrowleft') step(event.shiftKey ? -1 / 30 : -1);
    else if (key === 'arrowright') step(event.shiftKey ? 1 / 30 : 1);
    else if (key === 'escape') {
      this.editor.selection.set(null);
      this.pauseOptions.set(false);
      stage.still.set(null);
    } else if (key === 'delete' || key === 'backspace') {
      const sel = this.editor.selection();
      if (!sel) return;
      this.editor.removePart(sel.start, sel.end);
    } else return;
    event.preventDefault();
  }
}
