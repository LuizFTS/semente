import { Component, ElementRef, computed, effect, signal, untracked, viewChild } from '@angular/core';
import { CaptionBlock, EditPlan } from '../../core/models/plan.models';
import { BridgeService } from '../../core/services/bridge.service';
import { formatClock, formatSpan, parseTime } from '../../core/utils/time';
import { IconComponent } from '../../shared/components/icon';
import { EditorService } from './editor.service';
import {
  MIN_GAP,
  blockEnd,
  blockStart,
  blockText,
  clamp,
  clipEnd,
  clipStart,
  moveBlock,
  moveGap,
  ms,
  resizeBlock,
  restoreGap,
  sentenceBlocks,
  snap,
} from './plan-ops';

/** Seconds shown on each side of the clip, so there is room to extend it. */
const MARGIN = 8;
const BUCKETS = 1400;
/** Seconds on screen at the closest zoom: a millisecond is then a few pixels wide. */
const CLOSEST = 0.4;
/** From this zoom on, the wave is drawn again with the detail of what is on screen. */
const DETAIL_ZOOM = 3;
const STEPS = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120];

interface Wave {
  path: string;
  from: number;
  to: number;
}

@Component({
  selector: 'app-timeline',
  standalone: true,
  imports: [IconComponent],
  template: `
    <div class="tl-tools">
      @if (picked(); as p) {
        <div class="tl-exact">
          <span>{{ p.gap === null ? 'Remover de' : 'Removido de' }}</span>
          <input
            type="text"
            class="mono tabular"
            aria-label="Início do trecho"
            [title]="exactHint"
            [value]="exact(p.start)"
            (change)="typePoint($event, 'start')"
            (keydown)="nudge($event, 'start')" />
          <span>até</span>
          <input
            type="text"
            class="mono tabular"
            aria-label="Fim do trecho"
            [title]="exactHint"
            [value]="exact(p.end)"
            (change)="typePoint($event, 'end')"
            (keydown)="nudge($event, 'end')" />
          <input
            type="text"
            inputmode="numeric"
            class="mono tabular short"
            aria-label="Duração do trecho em milissegundos"
            [title]="exactHint"
            [value]="lengthMs(p)"
            (change)="typeLength($event)"
            (keydown)="nudge($event, 'end')" />
          <span>ms</span>
          @if (p.gap === null) {
            <button class="btn btn-sm" (click)="editor.removePart(p.start, p.end)">
              <app-icon name="scissors" [size]="12" />
              Remover
            </button>
          } @else {
            <button class="btn btn-sm" (click)="restore(p.gap)">
              <app-icon name="undo" [size]="12" />
              Trazer de volta
            </button>
          }
          <button class="btn btn-ghost btn-sm" title="Fechar" aria-label="Fechar" (click)="unpick()">
            <app-icon name="x" [size]="12" />
          </button>
        </div>
      } @else {
        <span class="tl-legend">
          Arraste as bordas para ajustar o corte · marque um trecho no áudio para removê-lo · clique no que foi removido
          para ajustar em milissegundos
        </span>
      }
      <button class="btn btn-ghost btn-sm" title="Afastar" [disabled]="zoom() <= 1" (click)="scale(1 / 1.6)">
        <app-icon name="minus" [size]="12" />
      </button>
      <button class="btn btn-ghost btn-sm" title="Aproximar (Ctrl + roda do mouse)" [disabled]="zoom() >= maxZoom()" (click)="scale(1.6)">
        <app-icon name="plus" [size]="12" />
      </button>
    </div>
    @if (editor.plan(); as plan) {
      <div #scroller class="tl-scroll" (wheel)="onWheel($event)" (scroll)="look()">
        <div #track class="tl-track" [style.width.%]="zoom() * 100">
          <div class="tl-ruler" (pointerdown)="scrub($event)">
            @for (tick of ticks().times; track tick) {
              <span class="tl-tick tabular" [style.left.%]="pct(tick)">{{ tickLabel(tick, ticks().decimals) }}</span>
            }
          </div>

          <div class="tl-audio" (pointerdown)="select($event)">
            <svg
              viewBox="0 0 1 100"
              preserveAspectRatio="none"
              [style.left.%]="place(shownWave().from)"
              [style.width.%]="place(shownWave().to) - place(shownWave().from)">
              <path [attr.d]="shownWave().path" />
            </svg>
            <div class="tl-out" [style.left]="0" [style.width.%]="pct(start(plan))"></div>
            <div class="tl-out" [style.left.%]="pct(end(plan))" [style.right]="0"></div>
            @for (gap of gaps(); track gap.index) {
              <div
                class="tl-gap"
                [class.active]="pickedGap() === gap.index"
                [style.left.%]="pct(gap.start)"
                [style.width.%]="pct(gap.end) - pct(gap.start)"
                [title]="'Removido: ' + span(gap.end - gap.start) + '. Arraste as bordas ou clique para ajustar.'"
                (pointerdown)="$event.stopPropagation()"
                (click)="pick(gap.index)">
                <button
                  title="Trazer de volta"
                  aria-label="Trazer de volta"
                  (click)="$event.stopPropagation(); restore(gap.index)">
                  <app-icon name="undo" [size]="11" />
                </button>
                <i class="l" (pointerdown)="dragGap($event, gap.index, 'start')"></i>
                <i class="r" (pointerdown)="dragGap($event, gap.index, 'end')"></i>
              </div>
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
                @if (!editor.dragging() && !selecting() && roomy(sel)) {
                  <button class="btn btn-sm" (pointerdown)="$event.stopPropagation()" (click)="editor.removePart(sel.start, sel.end)">
                    <app-icon name="scissors" [size]="12" />
                    Remover {{ span(sel.end - sel.start) }}
                  </button>
                }
                <i class="l" (pointerdown)="dragSelection($event, 'start')"></i>
                <i class="r" (pointerdown)="dragSelection($event, 'end')"></i>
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
  readonly exactHint = '↑ e ↓ mudam 1 ms. Com Shift, 10 ms';
  readonly zoom = signal(1);
  readonly selecting = signal(false);
  readonly range = signal({ from: 0, to: 1 }, { equal: (a, b) => a.from === b.from && a.to === b.to });
  readonly maxZoom = computed(() => Math.max(12, (this.range().to - this.range().from) / CLOSEST));
  /** What is on screen, in seconds. */
  readonly view = signal({ from: 0, to: 1 }, { equal: (a, b) => a.from === b.from && a.to === b.to });
  readonly wave = signal<Wave>({ path: '', from: 0, to: 1 });
  readonly detail = signal<Wave | null>(null);
  readonly shownWave = computed(() => {
    const d = this.detail();
    const { from, to } = this.view();
    return d && this.zoom() > DETAIL_ZOOM && d.from <= from && d.to >= to ? d : this.wave();
  });
  readonly pickedGap = signal<number | null>(null);
  /** The stretch whose exact times are being shown: a selection, or something already removed. */
  readonly picked = computed(() => {
    const sel = this.editor.selection();
    if (sel) return { gap: null, ...sel };
    const gap = this.gaps().find((g) => g.index === this.pickedGap());
    return gap ? { gap: gap.index, start: gap.start, end: gap.end } : null;
  });

  readonly ticks = computed(() => {
    const { from, to } = this.view();
    const length = to - from;
    const step = STEPS.find((s) => length / s <= 12) ?? 300;
    const times: number[] = [];
    // A screen more on each side, so scrolling never shows an empty ruler.
    const last = Math.min(this.range().to, to + length);
    for (let i = Math.ceil(Math.max(this.range().from, from - length) / step); i * step < last; i++) times.push(ms(i * step));
    return { times, decimals: step < 0.1 ? 2 : step < 1 ? 1 : 0 };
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

  readonly clock = (t: number): string => formatClock(t, 0);
  readonly tickLabel = formatClock;
  readonly exact = (t: number): string => formatClock(t, 3);
  readonly span = formatSpan;
  readonly from = blockStart;
  readonly to = blockEnd;
  readonly text = blockText;
  readonly start = (p: EditPlan): number => clipStart(p.cuts);
  readonly end = (p: EditPlan): number => clipEnd(p.cuts);

  private readonly scroller = viewChild<ElementRef<HTMLElement>>('scroller');
  private readonly track = viewChild<ElementRef<HTMLElement>>('track');
  private shownClip = '';
  private waveTop = 0;
  private detailTimer?: ReturnType<typeof setTimeout>;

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
      if (plan.clip_id !== this.shownClip) {
        this.zoom.set(1);
        this.pickedGap.set(null);
      }
      this.shownClip = plan.clip_id;
      this.range.set({ from: Math.max(0, a - MARGIN), to: Math.min(limit, b + MARGIN) });
    });
    effect(() => {
      const { from, to } = this.range();
      if (this.shownClip) void this.loadWave(from, to);
    });
    effect(() => {
      this.range();
      this.zoom();
      requestAnimationFrame(() => this.look());
    });
    effect(() => {
      const { from, to } = this.view();
      this.editor.preroll = Math.min(1.2, (to - from) / 4);
      const d = untracked(this.detail);
      const length = to - from;
      clearTimeout(this.detailTimer);
      if (this.zoom() <= DETAIL_ZOOM) return;
      if (d && d.from <= from && d.to >= to && d.to - d.from < length * 5) return;
      this.detailTimer = setTimeout(() => void this.loadDetail(from - length, to + length), 120);
    });
    effect(() => {
      if (this.editor.selection()) this.pickedGap.set(null);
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

  /** Like `pct`, for what may start or end outside the timeline. */
  place(t: number): number {
    const { from, to } = this.range();
    return ((t - from) / (to - from)) * 100;
  }

  /** Note which part of the track is on screen. */
  look(): void {
    const el = this.scroller()?.nativeElement;
    const box = this.track()?.nativeElement.getBoundingClientRect();
    if (!el || !box?.width) return;
    const { from, to } = this.range();
    const left = el.getBoundingClientRect().left;
    const at = (x: number): number => from + clamp((x - box.left) / box.width, 0, 1) * (to - from);
    this.view.set({ from: at(left), to: at(left + el.clientWidth) });
  }

  /** Distance that attracts the pointer to the edge of a word: a few pixels, at any zoom. */
  private reach(most: number): number {
    const width = this.track()?.nativeElement.getBoundingClientRect().width || 1;
    return Math.min(most, (6 * (this.range().to - this.range().from)) / width);
  }

  inRange(t: number): boolean {
    const { from, to } = this.range();
    return t >= from && t <= to;
  }

  private async loadWave(from: number, to: number): Promise<void> {
    try {
      const r = await this.bridge.invoke<{ peaks: number[]; top: number }>('waveform', { start: from, end: to, buckets: BUCKETS });
      const now = this.range();
      if (now.from !== from || now.to !== to) return;
      this.waveTop = r.top;
      this.detail.set(null);
      this.wave.set({ path: this.draw(r.peaks), from, to });
    } catch (err) {
      this.bridge.appendLog(`Onda do áudio: ${(err as Error).message}`, 'warn');
    }
  }

  /** The same wave, drawn again for a short stretch with everything there is to see in it. */
  private async loadDetail(from: number, to: number): Promise<void> {
    const range = this.range();
    const [start, end] = [Math.max(range.from, from), Math.min(range.to, to)];
    try {
      const { peaks } = await this.bridge.invoke<{ peaks: number[] }>('waveform', { start, end, buckets: BUCKETS * 3, top: this.waveTop });
      if (this.range() === range) this.detail.set({ path: this.draw(peaks), from: start, to: end });
    } catch {
      // The wave of the whole clip stays.
    }
  }

  private draw(peaks: number[]): string {
    const x = (i: number): string => (i / peaks.length).toFixed(5);
    const top = peaks.map((p, i) => `${x(i)} ${(50 - p * 48).toFixed(1)}`);
    const bottom = peaks.map((p, i) => `${x(i)} ${(50 + p * 48).toFixed(1)}`).reverse();
    return `M${top.join('L')}L${bottom.join('L')}Z`;
  }

  scale(by: number, anchor = 0.5): void {
    const el = this.scroller()?.nativeElement;
    const before = this.zoom();
    const next = clamp(before * by, 1, this.maxZoom());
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
    this.unpick();
    this.editor.playing.set(false);
    this.editor.seek(start);
    this.follow(
      event,
      (t, e) => {
        this.selecting.set(true);
        const plan = this.editor.plan()!;
        const points = e.altKey ? [] : this.editor.snapPoints();
        const reach = this.reach(0.08);
        const [a, b] = [start, t].map((v) => clamp(ms(snap(v, points, reach)), clipStart(plan.cuts), clipEnd(plan.cuts)));
        this.editor.selection.set(Math.abs(b - a) >= MIN_GAP ? { start: Math.min(a, b), end: Math.max(a, b) } : null);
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
      (t, e) => this.editor.trim(edge, t, e.altKey, this.reach(0.12)),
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

  // --- Exact times ----------------------------------------------------------------------------

  pick(index: number): void {
    this.editor.selection.set(null);
    this.pickedGap.set(index);
  }

  unpick(): void {
    this.editor.selection.set(null);
    this.pickedGap.set(null);
  }

  dragGap(event: PointerEvent, index: number, side: 'start' | 'end'): void {
    this.pick(index);
    this.editor.playing.set(false);
    this.editor.startDrag();
    this.follow(
      event,
      (t, e) => this.movePoint(side, e.altKey ? t : snap(t, this.editor.snapPoints(), this.reach(0.08))),
      () => this.editor.endDrag()
    );
  }

  dragSelection(event: PointerEvent, side: 'start' | 'end'): void {
    this.editor.playing.set(false);
    this.follow(event, (t, e) => this.movePoint(side, e.altKey ? t : snap(t, this.editor.snapPoints(), this.reach(0.08))));
  }

  /** Move one side of the selection or of the removed stretch being adjusted. */
  private movePoint(side: 'start' | 'end', t: number): void {
    const p = this.picked();
    const plan = this.editor.plan();
    if (!p || !plan) return;
    if (p.gap !== null) {
      const index = p.gap;
      this.editor.change((now) => ({ cuts: moveGap(now.cuts, index, side, t) }), `gap-${index}`);
    } else {
      const at =
        side === 'start'
          ? clamp(t, clipStart(plan.cuts), p.end - MIN_GAP)
          : clamp(t, p.start + MIN_GAP, clipEnd(plan.cuts));
      this.editor.selection.set({ start: p.start, end: p.end, [side]: ms(at) });
    }
    const now = this.picked();
    if (now) this.editor.seek(now[side]);
  }

  /** A short selection would be hidden by its own button; the one above the ruler does the same. */
  roomy(sel: { start: number; end: number }): boolean {
    const { from, to } = this.view();
    return (sel.end - sel.start) / (to - from) > 0.12;
  }

  lengthMs(p: { start: number; end: number }): number {
    return Math.round((p.end - p.start) * 1000);
  }

  typePoint(event: Event, side: 'start' | 'end'): void {
    const input = event.target as HTMLInputElement;
    try {
      this.movePoint(side, parseTime(input.value));
    } catch (err) {
      this.bridge.pushToast('err', (err as Error).message);
    }
    this.refill(input, side);
  }

  typeLength(event: Event): void {
    const input = event.target as HTMLInputElement;
    const value = Number(input.value.trim().replace(',', '.'));
    const p = this.picked();
    if (p && value > 0) this.movePoint('end', p.start + value / 1000);
    const now = this.picked();
    if (now) input.value = String(this.lengthMs(now));
  }

  nudge(event: KeyboardEvent, side: 'start' | 'end'): void {
    const p = this.picked();
    if (!p || (event.key !== 'ArrowUp' && event.key !== 'ArrowDown')) return;
    event.preventDefault();
    const by = (event.key === 'ArrowUp' ? 1 : -1) * (event.shiftKey ? 0.01 : 0.001);
    this.movePoint(side, p[side] + by);
  }

  /** What was typed may have been out of bounds: show what was really used. */
  private refill(input: HTMLInputElement, side: 'start' | 'end'): void {
    const now = this.picked();
    if (now) input.value = this.exact(now[side]);
  }

  restore(index: number): void {
    this.pickedGap.set(null);
    this.editor.change((p) => ({ cuts: restoreGap(p.cuts, index) }));
  }
}
