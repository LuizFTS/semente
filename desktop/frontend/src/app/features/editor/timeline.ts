import { Component, ElementRef, computed, effect, signal, untracked, viewChild } from '@angular/core';
import { CaptionBlock, EditPlan } from '../../core/models/plan.models';
import { BridgeService } from '../../core/services/bridge.service';
import { formatClock } from '../../core/utils/time';
import { IconComponent } from '../../shared/components/icon';
import { EditorService } from './editor.service';
import { blockEnd, blockStart, blockText, clamp, clipEnd, clipStart, moveBlock, resizeBlock, restoreGap, sentenceBlocks, snap } from './plan-ops';

/** Seconds shown on each side of the clip, so there is room to extend it. */
const MARGIN = 8;
const BUCKETS = 1400;
const MAX_TIMELINE_ZOOM = 12;

@Component({
  selector: 'app-timeline',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="tl-tools">
      <span class="tl-legend">
        Arraste as bordas para ajustar o corte · marque um trecho no áudio para removê-lo · arraste as legendas para
        mudar o tempo
      </span>
      <button class="btn btn-ghost btn-sm" title="Afastar" [disabled]="zoom() <= 1" (click)="scale(1 / 1.6)">
        <app-icon name="minus" [size]="12" />
      </button>
      <button class="btn btn-ghost btn-sm" title="Aproximar (Ctrl + roda do mouse)" [disabled]="zoom() >= maxZoom" (click)="scale(1.6)">
        <app-icon name="plus" [size]="12" />
      </button>
    </div>
    @if (editor.plan(); as plan) {
      <div #scroller class="tl-scroll" (wheel)="onWheel($event)">
        <div #track class="tl-track" [style.width.%]="zoom() * 100">
          <div class="tl-ruler" (pointerdown)="scrub($event)">
            @for (tick of ticks(); track tick) {
              <span class="tl-tick tabular" [style.left.%]="pct(tick)">{{ clock(tick) }}</span>
            }
          </div>

          <div class="tl-audio" (pointerdown)="select($event)">
            <svg viewBox="0 0 1 100" preserveAspectRatio="none">
              <path [attr.d]="wave().path" [attr.transform]="waveTransform()" />
            </svg>
            <div class="tl-out" [style.left]="0" [style.width.%]="pct(start(plan))"></div>
            <div class="tl-out" [style.left.%]="pct(end(plan))" [style.right]="0"></div>
            @for (gap of gaps(); track gap.index) {
              <button
                class="tl-gap"
                [style.left.%]="pct(gap.start)"
                [style.width.%]="pct(gap.end) - pct(gap.start)"
                [title]="'Removido: ' + (gap.end - gap.start).toFixed(1) + 's. Clique para trazer de volta.'"
                (pointerdown)="$event.stopPropagation()"
                (click)="restore(gap.index)">
                <app-icon name="undo" [size]="11" />
              </button>
            }
            @for (w of plan.warnings; track $index) {
              <span
                class="tl-warning"
                [title]="w.message"
                [style.left.%]="pct(w.start)"
                [style.width.%]="pct(w.end) - pct(w.start)"></span>
            }
            @if (editor.selection(); as sel) {
              <div class="tl-selection" [style.left.%]="pct(sel.start)" [style.width.%]="pct(sel.end) - pct(sel.start)">
                @if (!editor.dragging() && !selecting()) {
                  <button class="btn btn-sm" (pointerdown)="$event.stopPropagation()" (click)="editor.removePart(sel.start, sel.end)">
                    <app-icon name="scissors" [size]="12" />
                    Remover {{ (sel.end - sel.start).toFixed(1) }}s
                  </button>
                }
              </div>
            }
          </div>

          <div class="tl-captions">
            @for (b of blocks(); track b.id) {
              <div
                class="tl-block"
                [class.active]="editor.selectedBlock() === b.id"
                [class.off]="b.hidden || !plan.captions_on"
                [style.left.%]="pct(from(b))"
                [style.width.%]="pct(to(b)) - pct(from(b))"
                [title]="text(b) + (voiced() ? ' (a duração segue a voz)' : '')"
                (pointerdown)="dragBlock($event, b, 'move')">
                <i class="l" (pointerdown)="dragBlock($event, b, 'start')"></i>
                <span>{{ text(b) }}</span>
                @if (!voiced()) {
                  <i class="r" (pointerdown)="dragBlock($event, b, 'end')"></i>
                }
              </div>
            }
          </div>

          @if (plan.framing.mode === 'follow') {
            <div class="tl-framing">
              @for (k of plan.framing.keyframes; track k.t) {
                @if (inRange(k.t)) {
                  <button
                    class="tl-key"
                    [class.manual]="k.origin === 'manual'"
                    [style.left.%]="pct(k.t)"
                    [title]="(k.origin === 'manual' ? 'Posição ajustada por você' : 'Posição automática') + ' em ' + clock(k.t)"
                    (click)="editor.seek(k.t)"></button>
                }
              }
            </div>
          }

          <div class="tl-edge start" title="Início do corte" [style.left.%]="pct(start(plan))" (pointerdown)="trim($event, 'start')"></div>
          <div class="tl-edge end" title="Fim do corte" [style.left.%]="pct(end(plan))" (pointerdown)="trim($event, 'end')"></div>
          <div class="tl-head" [style.left.%]="pct(editor.playhead())"></div>
        </div>
      </div>
    }
  `,
})
export class TimelineComponent {
  readonly maxZoom = MAX_TIMELINE_ZOOM;
  readonly zoom = signal(1);
  readonly selecting = signal(false);
  readonly range = signal({ from: 0, to: 1 }, { equal: (a, b) => a.from === b.from && a.to === b.to });
  readonly wave = signal({ path: '', from: 0, to: 1 });

  readonly ticks = computed(() => {
    const { from, to } = this.range();
    const step = [0.5, 1, 2, 5, 10, 15, 30, 60].find((s) => (to - from) / s <= 12 * this.zoom()) ?? 120;
    const out: number[] = [];
    for (let t = Math.ceil(from / step) * step; t < to; t += step) out.push(t);
    return out;
  });
  readonly gaps = computed(() => {
    const cuts = this.editor.plan()?.cuts ?? [];
    return cuts.slice(0, -1).map((c, index) => ({ index, start: c.end, end: cuts[index + 1].start }));
  });
  /** With translated captions, the blocks are the translated sentences. */
  readonly translated = computed(() => !!this.editor.plan()?.translation?.captions);
  readonly voiced = computed(() => this.translated() && !!this.editor.plan()?.translation?.audio);
  readonly blocks = computed(() => {
    const { from, to } = this.range();
    const list = this.translated() ? sentenceBlocks(this.editor.sentenceList()) : (this.editor.plan()?.captions ?? []);
    return list.filter((b) => blockEnd(b) > from && blockStart(b) < to);
  });
  readonly waveTransform = computed(() => {
    const { from, to } = this.range();
    const w = this.wave();
    return `translate(${(w.from - from) / (to - from)} 0) scale(${(w.to - w.from) / (to - from)} 1)`;
  });

  readonly clock = (t: number): string => formatClock(t, 0);
  readonly from = blockStart;
  readonly to = blockEnd;
  readonly text = blockText;
  readonly start = (p: EditPlan): number => clipStart(p.cuts);
  readonly end = (p: EditPlan): number => clipEnd(p.cuts);

  private readonly scroller = viewChild<ElementRef<HTMLElement>>('scroller');
  private readonly track = viewChild<ElementRef<HTMLElement>>('track');
  private shownClip = '';

  constructor(
    public bridge: BridgeService,
    public editor: EditorService
  ) {
    // The visible range only moves when the clip changes or its edges get close to the limits.
    effect(() => {
      const plan = this.editor.plan();
      const duration = this.bridge.videoDuration();
      if (!plan || this.editor.dragging()) return;
      const [a, b] = [clipStart(plan.cuts), clipEnd(plan.cuts)];
      const { from, to } = untracked(this.range);
      const limit = duration || Infinity;
      const tight = (a - from < 2 && from > 0) || (to - b < 2 && to < limit);
      const loose = b - a < (to - from) * 0.35;
      if (plan.clip_id === this.shownClip && !tight && !loose) return;
      if (plan.clip_id !== this.shownClip) this.zoom.set(1);
      this.shownClip = plan.clip_id;
      this.range.set({ from: Math.max(0, a - MARGIN), to: Math.min(limit, b + MARGIN) });
    });
    effect(() => {
      const { from, to } = this.range();
      if (this.shownClip) void this.loadWave(from, to);
    });
    // Keep the playhead visible when the timeline is zoomed in.
    effect(() => {
      const t = this.editor.playhead();
      const el = this.scroller()?.nativeElement;
      if (!el || untracked(this.zoom) === 1 || this.editor.dragging()) return;
      const x = (this.pct(t) / 100) * el.scrollWidth;
      if (x < el.scrollLeft || x > el.scrollLeft + el.clientWidth - 24) el.scrollLeft = x - el.clientWidth * 0.2;
    });
  }

  pct(t: number): number {
    const { from, to } = this.range();
    return clamp(((t - from) / (to - from)) * 100, 0, 100);
  }

  inRange(t: number): boolean {
    const { from, to } = this.range();
    return t >= from && t <= to;
  }

  private async loadWave(from: number, to: number): Promise<void> {
    try {
      const { peaks } = await this.bridge.invoke<{ peaks: number[] }>('waveform', { start: from, end: to, buckets: BUCKETS });
      const now = this.range();
      if (now.from !== from || now.to !== to) return;
      const x = (i: number): string => (i / peaks.length).toFixed(5);
      const top = peaks.map((p, i) => `${x(i)} ${(50 - p * 48).toFixed(1)}`);
      const bottom = peaks.map((p, i) => `${x(i)} ${(50 + p * 48).toFixed(1)}`).reverse();
      this.wave.set({ path: `M${top.join('L')}L${bottom.join('L')}Z`, from, to });
    } catch (err) {
      this.bridge.appendLog(`Onda do áudio: ${(err as Error).message}`, 'warn');
    }
  }

  scale(by: number, anchor = 0.5): void {
    const el = this.scroller()?.nativeElement;
    const before = this.zoom();
    const next = clamp(before * by, 1, MAX_TIMELINE_ZOOM);
    this.zoom.set(next);
    if (!el) return;
    const point = el.scrollLeft + el.clientWidth * anchor;
    requestAnimationFrame(() => (el.scrollLeft = (point * next) / before - el.clientWidth * anchor));
  }

  onWheel(event: WheelEvent): void {
    const el = this.scroller()!.nativeElement;
    if (event.ctrlKey) {
      event.preventDefault();
      this.scale(event.deltaY < 0 ? 1.25 : 1 / 1.25, (event.clientX - el.getBoundingClientRect().left) / el.clientWidth);
    } else if (this.zoom() > 1) {
      event.preventDefault();
      el.scrollLeft += event.deltaY + event.deltaX;
    }
  }

  // --- Pointer gestures -----------------------------------------------------------------------

  private timeAt(clientX: number): number {
    const box = this.track()!.nativeElement.getBoundingClientRect();
    const { from, to } = this.range();
    return from + clamp((clientX - box.left) / box.width, 0, 1) * (to - from);
  }

  /** Follow the pointer until it is released. `move` gets the time under it and if it really moved. */
  private follow(event: PointerEvent, move: (t: number, e: PointerEvent) => void, done?: (moved: boolean) => void): void {
    if (event.button !== 0) return;
    event.preventDefault();
    event.stopPropagation();
    const el = event.currentTarget as HTMLElement;
    let moved = false;
    el.setPointerCapture(event.pointerId);
    const onMove = (e: PointerEvent): void => {
      if (!moved && Math.abs(e.clientX - event.clientX) < 3) return;
      moved = true;
      move(this.timeAt(e.clientX), e);
    };
    const onEnd = (): void => {
      el.removeEventListener('pointermove', onMove);
      el.removeEventListener('pointerup', onEnd);
      el.removeEventListener('pointercancel', onEnd);
      done?.(moved);
    };
    el.addEventListener('pointermove', onMove);
    el.addEventListener('pointerup', onEnd);
    el.addEventListener('pointercancel', onEnd);
  }

  scrub(event: PointerEvent): void {
    this.editor.playing.set(false);
    this.editor.seek(this.timeAt(event.clientX));
    this.follow(event, (t) => this.editor.seek(t));
  }

  select(event: PointerEvent): void {
    const start = this.timeAt(event.clientX);
    this.editor.selection.set(null);
    this.editor.playing.set(false);
    this.editor.seek(start);
    this.follow(
      event,
      (t) => {
        this.selecting.set(true);
        const plan = this.editor.plan()!;
        const points = this.editor.snapPoints();
        const [a, b] = [start, t].map((v) => clamp(snap(v, points, 0.08), clipStart(plan.cuts), clipEnd(plan.cuts)));
        this.editor.selection.set(Math.abs(b - a) > 0.1 ? { start: Math.min(a, b), end: Math.max(a, b) } : null);
        this.editor.seek(b);
      },
      () => this.selecting.set(false)
    );
  }

  trim(event: PointerEvent, edge: 'start' | 'end'): void {
    this.editor.playing.set(false);
    this.editor.startDrag();
    this.follow(
      event,
      (t, e) => this.editor.trim(edge, t, e.altKey),
      () => this.editor.endDrag()
    );
  }

  dragBlock(event: PointerEvent, block: CaptionBlock, part: 'move' | 'start' | 'end'): void {
    const original = this.editor.plan()!.captions;
    const sentences = this.translated() ? this.editor.sentenceList() : null;
    const grabbed = this.timeAt(event.clientX);
    this.editor.playing.set(false);
    this.editor.startDrag();
    this.follow(
      event,
      (t) => {
        if (sentences) {
          this.editor.moveSentence(sentences, block.id, part, part === 'move' ? t - grabbed : t);
          return;
        }
        this.editor.changeBlocks(() =>
          part === 'move' ? moveBlock(original, block.id, t - grabbed) : resizeBlock(original, block.id, part, t)
        );
      },
      (moved) => {
        this.editor.endDrag();
        if (!moved) this.editor.selectBlock(block);
      }
    );
  }

  restore(index: number): void {
    this.editor.change((p) => ({ cuts: restoreGap(p.cuts, index) }));
  }
}
