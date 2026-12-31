import { AfterViewInit, Component, ElementRef, OnDestroy, computed, effect, signal, untracked, viewChild } from '@angular/core';
import JASSUB from 'jassub';
import { resolveGrade } from '../../core/models/grade-presets';
import { EditPlan, Framing } from '../../core/models/plan.models';
import { BridgeService } from '../../core/services/bridge.service';
import { IconComponent } from '../../shared/components/icon';
import { EditorService } from './editor.service';
import {
  DYNAMIC_ZOOM,
  clamp,
  clipEnd,
  clipStart,
  cropBox,
  cutsDuration,
  dubDrift,
  gradePreview,
  nextPlayable,
  placeFrame,
  toOutput,
} from './plan-ops';

const asset = (file: string): string => new URL(`jassub/${file}`, document.baseURI).href;
/** Extra seconds converted around the clip when the browser can't play the original file. */
const PROXY_MARGIN = 10;
/** Maximum drift in seconds before the dub is restarted at the preview's position. */
const DUB_DRIFT_LIMIT = 0.08;
/** At a removed part the picture may take a moment to continue; the dub plays on for this long. */
const DUB_GRACE_SECONDS = 0.25;
/** Short fade-in on dub start to avoid clicks. */
const DUB_RAMP_SECONDS = 0.01;

/**
 * The 9:16 stage. Plays the original video cropped, colored and captioned with the same rules (and
 * the same subtitle engine, libass) as the final render, without rendering anything.
 */
@Component({
  selector: 'app-preview-stage',
  standalone: true,
  imports: [IconComponent],
  template: `
    <svg width="0" height="0" style="position: absolute" aria-hidden="true">
      <filter id="grade-preview" color-interpolation-filters="sRGB" x="0" y="0" width="100%" height="100%">
        <feComponentTransfer>
          <feFuncR type="table" [attr.tableValues]="look().r" />
          <feFuncG type="table" [attr.tableValues]="look().g" />
          <feFuncB type="table" [attr.tableValues]="look().b" />
        </feComponentTransfer>
        <feColorMatrix type="saturate" [attr.values]="look().saturation" />
      </filter>
    </svg>
    <div
      #stage
      class="stage"
      [class.movable]="!still()"
      [style.aspect-ratio]="bridge.settings().width + ' / ' + bridge.settings().height"
      (pointerdown)="startMove($event)">
      <div #zoom class="stage-zoom">
        <video #videoA preload="auto" playsinline crossorigin="anonymous"></video>
        <video #videoB preload="auto" playsinline crossorigin="anonymous"></video>
      </div>
      <div #captions class="stage-captions"></div>
      <div #fade class="stage-fade"></div>
      @if (bridge.settings().progress_bar) {
        <div class="stage-progress"><div #bar [style.background]="editor.style().highlight"></div></div>
      }
      @if (guides()) {
        <div class="stage-guides"><span>Área coberta pelos botões do Shorts</span></div>
      }
      @if (moving()) {
        <div class="stage-hint">
          {{ editor.plan()?.framing?.mode === 'fixed' ? 'Posição do corte inteiro' : 'Posição a partir deste momento' }}
        </div>
      }
      @if (still(); as s) {
        <div class="stage-still" (pointerdown)="$event.stopPropagation()">
          @if (s.kind === 'plan_frame') {
            <img [src]="s.url" alt="Quadro exato da renderização" />
          } @else {
            <video [src]="s.url" autoplay controls></video>
          }
          <button class="btn btn-sm" (click)="still.set(null)">
            <app-icon name="x" [size]="12" />
            {{ s.kind === 'plan_frame' ? 'Fechar quadro exato' : 'Fechar prova' }}
          </button>
        </div>
      }
      @if (message(); as m) {
        <div class="stage-message" [class.err]="!!failure()" (pointerdown)="$event.stopPropagation()">
          <span>{{ m }}</span>
          @if (failure()) {
            <button class="btn btn-sm" (click)="retry()">
              <app-icon name="refresh" [size]="12" />
              Tentar de novo
            </button>
          } @else {
            <span class="spinner"></span>
          }
        </div>
      }
    </div>
  `,
})
export class PreviewStageComponent implements AfterViewInit, OnDestroy {
  readonly guides = signal(false);
  readonly muted = signal(false);
  readonly moving = signal(false);
  readonly still = signal<{ kind: 'plan_frame' | 'plan_proof'; url: string } | null>(null);
  readonly look = computed(() => gradePreview(resolveGrade(this.editor.grade())));
  readonly failure = computed(() => this.editor.failed()[this.editor.clipId() ?? ''] || this.mediaError());
  readonly message = computed(() => {
    if (this.failure()) return this.failure();
    if (!this.editor.plan()) return 'Preparando o corte: procurando o pregador e montando as legendas...';
    return this.converting() || (this.unplayable() && !this.proxy()) ? 'Convertendo o trecho para a prévia...' : '';
  });

  private readonly mediaError = signal('');
  private readonly converting = signal(false);
  /** Some files (AVI, old codecs) don't play in the browser: a converted copy of [start, end] is used instead. */
  private readonly unplayable = signal(false);
  private readonly proxy = signal<{ start: number; end: number } | null>(null);

  private readonly stage = viewChild.required<ElementRef<HTMLElement>>('stage');
  private readonly zoom = viewChild.required<ElementRef<HTMLElement>>('zoom');
  private readonly captions = viewChild.required<ElementRef<HTMLElement>>('captions');
  private readonly fade = viewChild.required<ElementRef<HTMLElement>>('fade');
  private readonly bar = viewChild<ElementRef<HTMLElement>>('bar');
  private readonly videoA = viewChild.required<ElementRef<HTMLVideoElement>>('videoA');
  private readonly videoB = viewChild.required<ElementRef<HTMLVideoElement>>('videoB');

  /** Two players over the same file: while one plays, the other waits at the next cut. */
  private players: HTMLVideoElement[] = [];
  private front = 0;
  private waitingAt = -1;
  private pendingSeek: number | null = null;
  private frameId = 0;
  private audio?: {
    context: AudioContext;
    original: GainNode;
    master: GainNode;
    dubGain: GainNode;
    playersConnected: boolean;
  };
  private dubFile = '';
  private dubBuffer: AudioBuffer | null = null;
  private dubSource: AudioBufferSourceNode | null = null;
  private dubPlayedFrom = 0;
  private dubStartedAt = 0;
  private dubInStep = 0;
  private dubPastEnd = false;
  private dubRequest = 0;
  private destroyed = false;
  private libass?: JASSUB;
  private libassFont = '';
  private painted = '';
  private captionQueue: Promise<void> = Promise.resolve();
  private proxyRequest = 0;

  constructor(
    public bridge: BridgeService,
    public editor: EditorService
  ) {
    effect(() => {
      const request = this.editor.seekRequest();
      if (!request || !this.players.length) return;
      untracked(() => {
        this.still.set(null);
        this.seekTo(request.t);
        if (request.play) this.play();
      });
    });
    effect(() => {
      const script = this.editor.script();
      if (!script || !this.players.length) return;
      untracked(() => this.queueCaptions(script.ass, script.font));
    });
    effect(() => {
      if (!this.editor.playing()) {
        this.players.forEach((v) => v.pause());
        this.stopDub();
      }
    });
    // The converted copy covers only one stretch: follow the clip when it leaves it.
    effect(() => {
      const plan = this.editor.plan();
      const proxy = this.proxy();
      if (!plan || !this.unplayable() || this.editor.dragging()) return;
      if (!proxy || clipStart(plan.cuts) < proxy.start || clipEnd(plan.cuts) > proxy.end)
        untracked(() => void this.convert(plan));
    });
    effect(() => {
      this.bridge.sourceVersion();
      if (this.players.length) untracked(() => void this.load());
    });
    // Stale results don't belong to the clip on screen.
    effect(() => {
      this.editor.clipId();
      this.still.set(null);
    });
    // Keep the mixed preview dub track decoded for the open clip.
    effect(() => {
      const dub = this.editor.dub();
      const clipId = this.editor.clipId();
      const file = dub && dub.clip_id === clipId ? dub.file : '';
      untracked(() => {
        if (!file) {
          this.clearDub();
          return;
        }
        if (file === this.dubFile) return;
        void this.loadDub(file);
      });
    });
  }

  ngAfterViewInit(): void {
    this.players = [this.videoA().nativeElement, this.videoB().nativeElement];
    this.players.forEach((v, i) => {
      v.addEventListener('error', () => i === this.front && this.onMediaError());
      v.addEventListener('ended', () => i === this.front && this.finish());
      v.addEventListener('loadedmetadata', () => i === this.front && !v.videoWidth && this.onMediaError());
      v.addEventListener('seeked', () => {
        if (i !== this.front || this.pendingSeek === null) return;
        const t = this.pendingSeek;
        this.pendingSeek = null;
        this.seekTo(t);
      });
    });
    void this.load();
    const script = this.editor.script();
    if (script) this.queueCaptions(script.ass, script.font);
    const loop = (): void => {
      this.frameId = requestAnimationFrame(loop);
      this.tick();
    };
    loop();
  }

  ngOnDestroy(): void {
    this.destroyed = true;
    cancelAnimationFrame(this.frameId);
    this.editor.playing.set(false);
    this.clearDub();
    this.players.forEach((v) => {
      v.pause();
      v.removeAttribute('src');
      v.load();
    });
    this.players = [];
    this.proxyRequest++;
    void this.libass?.destroy();
    void this.audio?.context.close();
    this.audio = undefined;
  }

  // --- Media ----------------------------------------------------------------------------------

  private get origin(): number {
    return this.proxy()?.start ?? 0;
  }

  private async load(): Promise<void> {
    this.unplayable.set(false);
    this.proxy.set(null);
    this.mediaError.set('');
    const base = await this.bridge.ensureMediaBaseUrl();
    if (base && this.bridge.sourcePath()) this.setSource(`${base}/source?v=${this.bridge.sourceVersion()}`);
  }

  private setSource(url: string): void {
    this.waitingAt = -1;
    this.pendingSeek = null;
    this.players.forEach((v) => (v.src = url));
    this.seekTo(this.editor.playhead());
  }

  private onMediaError(): void {
    this.editor.playing.set(false);
    if (this.unplayable()) this.mediaError.set('Não foi possível reproduzir este vídeo.');
    else this.unplayable.set(true);
  }

  /** Convert only the stretch being edited. */
  private async convert(plan: EditPlan): Promise<void> {
    if (!this.players.length) return;
    const id = ++this.proxyRequest;
    const start = Math.max(0, clipStart(plan.cuts) - PROXY_MARGIN);
    const end = clipEnd(plan.cuts) + PROXY_MARGIN;
    this.proxy.set({ start, end });
    this.converting.set(true);
    this.mediaError.set('');
    try {
      const url = await this.bridge.generatePreview(start, end);
      if (id === this.proxyRequest) this.setSource(url);
    } catch (err) {
      if (id === this.proxyRequest) this.mediaError.set(String(err));
    } finally {
      if (id === this.proxyRequest) this.converting.set(false);
    }
  }

  retry(): void {
    const id = this.editor.clipId();
    if (this.mediaError()) void this.load();
    if (id) void this.editor.ensurePlan(id);
  }

  // --- Playback -------------------------------------------------------------------------------

  toggle(): void {
    if (this.editor.playing()) this.editor.playing.set(false);
    else this.play();
  }

  private play(): void {
    const plan = this.editor.plan();
    if (!plan) return;
    this.still.set(null);
    this.openAudio();
    const from = nextPlayable(plan.cuts, this.editor.playhead());
    if (from === null || from !== this.editor.playhead()) this.seekTo(from ?? clipStart(plan.cuts));
    this.editor.playing.set(true);
    this.players[this.front].play().catch(() => this.editor.playing.set(false));
  }

  private finish(): void {
    this.editor.playing.set(false);
    const plan = this.editor.plan();
    if (plan) this.seekTo(clipStart(plan.cuts));
  }

  private seekTo(t: number): void {
    this.stopDub();
    this.dubPastEnd = false;
    this.editor.playhead.set(t);
    const video = this.players[this.front];
    // While a seek is running only the latest one matters: this keeps scrubbing responsive.
    if (video.seeking) this.pendingSeek = t;
    else video.currentTime = Math.max(0, t - this.origin);
  }

  private tick(): void {
    const plan = this.editor.plan();
    const source = this.bridge.video();
    if (!plan || !source || !this.players.length) return;
    const video = this.players[this.front];
    let t = this.editor.playhead();
    if (this.editor.playing() && !video.seeking && this.pendingSeek === null) {
      t = video.currentTime + this.origin;
      const next = nextPlayable(plan.cuts, t + 0.008);
      if (next === null) return this.finish();
      if (next > t + 0.02) {
        this.jumpTo(next);
        t = next;
      } else {
        const following = plan.cuts.find((c) => c.start > t);
        if (following) this.waitAt(following.start);
      }
      this.editor.playhead.set(t);
    }
    this.paint(t, plan.cuts, plan.framing, source);
    if (this.audio) {
      const muted = this.muted();
      const translation = plan.translation;
      this.audio.master.gain.value = muted ? 0 : Math.pow(10, plan.volume_db / 20);
      this.audio.original.gain.value = translation?.audio
        ? translation.original_db === null
          ? 0
          : Math.pow(10, translation.original_db / 20)
        : 1;
    }
    this.syncDub(toOutput(plan.cuts, t), video);
  }

  /** Park the idle player at the next cut, so the join plays without a pause. */
  private waitAt(t: number): void {
    if (this.waitingAt === t) return;
    this.waitingAt = t;
    this.players[1 - this.front].currentTime = Math.max(0, t - this.origin);
  }

  private jumpTo(t: number): void {
    const idle = this.players[1 - this.front];
    const ready = this.waitingAt === t && !idle.seeking && idle.readyState >= 2;
    if (!ready) {
      this.players[this.front].currentTime = Math.max(0, t - this.origin);
      return;
    }
    void idle.play().catch(() => this.editor.playing.set(false));
    this.players[this.front].pause();
    this.front = 1 - this.front;
    this.waitingAt = -1;
  }

  private ensureAudioContext() {
    if (this.audio) return this.audio;
    const context = new AudioContext();
    const master = context.createGain();
    const original = context.createGain();
    const dubGain = context.createGain();
    original.gain.value = 0; // tick() sets the real level before anything can be heard
    original.connect(master);
    dubGain.connect(master);
    master.connect(context.destination);
    this.audio = { context, original, master, dubGain, playersConnected: false };
    return this.audio;
  }

  private openAudio(): void {
    const audio = this.ensureAudioContext();
    if (!audio.playersConnected) {
      this.players.forEach((v) => audio.context.createMediaElementSource(v).connect(audio.original));
      audio.playersConnected = true;
    }
    void audio.context.resume();
  }

  private clearDub(): void {
    this.dubRequest++;
    this.dubFile = '';
    this.dubBuffer = null;
    this.dubPastEnd = false;
    this.stopDub();
  }

  private async loadDub(file: string): Promise<void> {
    this.stopDub();
    this.dubBuffer = null;
    this.dubPastEnd = false;
    this.dubFile = file;
    const req = ++this.dubRequest;
    try {
      const base = await this.bridge.ensureMediaBaseUrl();
      if (this.destroyed || req !== this.dubRequest) return;
      if (!base) throw new Error('Endereço da mídia indisponível.');
      const response = await fetch(`${base}/cache/${file}`);
      if (this.destroyed || req !== this.dubRequest) return;
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.arrayBuffer();
      if (this.destroyed || req !== this.dubRequest) return;
      const audio = this.ensureAudioContext();
      const buffer = await audio.context.decodeAudioData(data);
      if (this.destroyed || req !== this.dubRequest) return;
      this.dubBuffer = buffer;
      this.dubPastEnd = false;
    } catch (err) {
      if (this.destroyed || req !== this.dubRequest) return;
      this.dubFile = '';
      this.bridge.appendLog(`Prévia da dublagem: ${String(err)}`, 'warn');
    }
  }

  private syncDub(out: number, video: HTMLVideoElement): void {
    const audio = this.audio;
    const buffer = this.dubBuffer;
    const audible = !!audio && !!buffer && this.editor.playing() && audio.context.state === 'running';
    const moving = !video.seeking && !video.paused && this.pendingSeek === null;
    if (audible && !moving && this.dubSource && audio.context.currentTime - this.dubInStep < DUB_GRACE_SECONDS) return;
    if (!audible || !moving) {
      this.dubPastEnd = false;
      this.stopDub();
      return;
    }
    this.dubInStep = audio.context.currentTime;
    if (out >= buffer.duration) {
      this.dubPastEnd = true;
      this.stopDub();
      return;
    }
    if (this.dubPastEnd) return;
    if (this.dubSource) {
      if (dubDrift(this.dubPlayedFrom, this.dubStartedAt, audio.context.currentTime, out) <= DUB_DRIFT_LIMIT) return;
      this.stopDub();
    }
    this.startDub(buffer, Math.max(0, out));
  }

  private startDub(buffer: AudioBuffer, offset: number): void {
    const audio = this.audio;
    if (!audio || offset >= buffer.duration) return;
    this.stopDub();
    const source = audio.context.createBufferSource();
    source.buffer = buffer;
    source.connect(audio.dubGain);
    source.onended = () => {
      if (this.dubSource !== source) return;
      this.dubSource = null;
      this.dubPastEnd = true;
    };
    const now = audio.context.currentTime;
    audio.dubGain.gain.cancelScheduledValues(now);
    audio.dubGain.gain.setValueAtTime(0, now);
    audio.dubGain.gain.linearRampToValueAtTime(1, now + DUB_RAMP_SECONDS);
    source.start(0, offset);
    this.dubSource = source;
    this.dubPlayedFrom = offset;
    this.dubStartedAt = now;
    this.dubPastEnd = false;
  }

  private stopDub(): void {
    const source = this.dubSource;
    if (!source) return;
    this.dubSource = null;
    source.onended = null;
    try {
      source.stop();
    } catch {
      // Stopping an already stopped or unstarted node throws.
    }
    source.disconnect();
  }

  // --- Picture --------------------------------------------------------------------------------

  private paint(t: number, cuts: { start: number; end: number }[], framing: Framing, source: { width: number; height: number }): void {
    const settings = this.bridge.settings();
    const total = cutsDuration(cuts);
    const out = toOutput(cuts, t);
    const box = cropBox(framing, t, source, settings);
    this.players.forEach((v, i) => {
      v.style.width = `${(source.width / box.w) * 100}%`;
      v.style.height = `${(source.height / box.h) * 100}%`;
      v.style.transform = `translate(${(-box.x / source.width) * 100}%, ${(-box.y / source.height) * 100}%)`;
      v.style.opacity = i === this.front ? '1' : '0';
    });
    const zoom = this.editor.dynamicZoom() ? 1 + DYNAMIC_ZOOM * Math.min(1, out / total) : 1;
    this.zoom().nativeElement.style.transform = `scale(${zoom})`;
    // While editing, the last moments stay visible: the fade only shows during playback.
    const fade = Math.min(settings.video_fade_out, total / 3);
    const dark = this.editor.playing() && fade > 0.02 ? clamp((out - (total - fade)) / fade, 0, 1) : 0;
    this.fade().nativeElement.style.opacity = String(dark);
    const bar = this.bar();
    if (bar) bar.nativeElement.style.width = `${(out / total) * 100}%`;
    this.drawCaptions(t);
  }

  /** One at a time: creating the renderer and changing its script must not overlap. */
  private queueCaptions(ass: string, font: string): void {
    this.captionQueue = this.captionQueue
      .then(() => (this.players.length ? this.showCaptions(ass, font) : undefined))
      .catch((err) => this.bridge.appendLog(`As legendas da prévia não carregaram: ${String(err)}`, 'warn'));
  }

  private async showCaptions(ass: string, font: string): Promise<void> {
    if (this.libass && this.libassFont === font) {
      await this.libass.ready;
      await this.libass.renderer.setTrack(ass);
      this.painted = '';
      return;
    }
    await this.libass?.destroy();
    const host = this.captions().nativeElement;
    const canvas = document.createElement('canvas');
    host.replaceChildren(canvas);
    this.libassFont = font;
    this.libass = new JASSUB({
      canvas,
      subContent: ass,
      workerUrl: asset('worker.js'),
      wasmUrl: asset('jassub-worker.wasm'),
      wasmWorkerUrl: asset('jassub-worker.js'),
      modernWasmUrl: asset('jassub-worker-modern.wasm'),
      modernWasmWorkerUrl: asset('jassub-worker-modern.js'),
      fonts: [`${await this.bridge.ensureMediaBaseUrl()}/cache/${font}`],
      defaultFont: 'Anton',
      queryFonts: false,
    });
    await this.libass.ready;
    this.painted = '';
  }

  private drawCaptions(t: number): void {
    const libass = this.libass;
    const key = t.toFixed(3);
    if (!libass?.renderer || key === this.painted) return;
    this.painted = key;
    const { width, height } = this.bridge.settings();
    void libass.manualRender({ expectedDisplayTime: performance.now(), width, height, mediaTime: t }, true);
  }

  // --- Moving the frame -----------------------------------------------------------------------

  startMove(event: PointerEvent): void {
    const plan = this.editor.plan();
    const source = this.bridge.video();
    if (event.button !== 0 || !plan || !source || this.still()) return;
    const stage = this.stage().nativeElement;
    const { width } = stage.getBoundingClientRect();
    const t = this.editor.playhead();
    const box = cropBox(plan.framing, t, source, this.bridge.settings());
    const scale = box.w / width;
    // Start from what is visible: near the borders the stored center can be past the limit.
    const from = { x: (box.x + box.w / 2) / source.width, y: (box.y + box.h / 2) / source.height };
    const limit = (v: number, size: number, total: number): number => clamp(v, size / 2 / total, 1 - size / 2 / total);
    let moved = false;
    stage.setPointerCapture(event.pointerId);
    const move = (e: PointerEvent): void => {
      const dx = e.clientX - event.clientX;
      const dy = e.clientY - event.clientY;
      if (!moved) {
        if (Math.hypot(dx, dy) < 4) return;
        moved = true;
        this.editor.playing.set(false);
        this.editor.startDrag();
        this.moving.set(true);
      }
      const x = limit(from.x - (dx * scale) / source.width, box.w, source.width);
      const y = limit(from.y - (dy * scale) / source.height, box.h, source.height);
      this.editor.change({ framing: placeFrame(plan.framing, t, x, y) });
    };
    const end = (): void => {
      stage.removeEventListener('pointermove', move);
      stage.removeEventListener('pointerup', end);
      stage.removeEventListener('pointercancel', end);
      if (moved) {
        this.moving.set(false);
        this.editor.endDrag();
      } else this.toggle();
    };
    stage.addEventListener('pointermove', move);
    stage.addEventListener('pointerup', end);
    stage.addEventListener('pointercancel', end);
  }

  async show(kind: 'plan_frame' | 'plan_proof'): Promise<void> {
    this.editor.playing.set(false);
    const id = this.editor.clipId();
    const url = await this.editor.preview(kind, this.editor.playhead());
    if (url && id === this.editor.clipId()) this.still.set({ kind, url });
  }
}
