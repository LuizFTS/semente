import { CommonModule } from '@angular/common';
import {
  Component,
  ElementRef,
  Input,
  OnChanges,
  OnDestroy,
  SimpleChanges,
  ViewChild,
  signal,
} from '@angular/core';
import { TranscriptSegment } from '../../core/models/studio.models';
import { BridgeService } from '../../core/services/bridge.service';
import { formatTime } from '../../core/utils/time';
import { IconComponent } from '../../shared/components/icon';

@Component({
  selector: 'app-clip-preview',
  standalone: true,
  imports: [CommonModule, IconComponent],
  template: `
    <div class="clip-preview">
      <div class="clip-preview-head">
        <span class="clip-preview-label">Vídeo original</span>
        <span class="tag tabular">
          @if (mode() === 'fallback') {
            Rápido
          } @else {
            Direto
          }
          · {{ fmt(duration) }}
        </span>
      </div>

      @if (!hasSource) {
        <div class="clip-preview-empty">
          Analise um vídeo em Origem para visualizar o trecho.
        </div>
      } @else {
        <div class="clip-preview-stage">
          @if (loading()) {
            <div class="clip-preview-overlay">
              <span>Gerando preview rápido...</span>
            </div>
          } @else if (errorMsg()) {
            <div class="clip-preview-overlay err">
              <span>{{ errorMsg() }}</span>
              <button type="button" class="btn btn-sm" (click)="triggerFallback()">
                <app-icon name="refresh" [size]="12" />
                Tentar novamente
              </button>
            </div>
          }
          <video
            #videoEl
            preload="metadata"
            playsinline
            [muted]="muted()"
            [src]="videoUrl()"
            (loadedmetadata)="onLoadedMetadata()"
            (timeupdate)="onTimeUpdate()"
            (play)="playing.set(true)"
            (pause)="playing.set(false)"
            (ended)="onEnded()"
            (error)="onVideoError()"></video>
        </div>

        <div class="clip-preview-seek">
          <input
            type="range"
            min="0"
            [max]="duration || 1"
            step="0.05"
            [value]="relTime()"
            (input)="onSeek($event)"
            [disabled]="!mediaReady() || loading()"
            aria-label="Posição dentro do trecho" />
          <div class="clip-preview-times tabular">
            <span>{{ fmt(relTime()) }} / {{ fmt(duration) }}</span>
            <span class="muted">
              Vídeo: {{ fmt(absTime) }}
            </span>
          </div>
        </div>

        <div class="clip-preview-controls">
          <button
            type="button"
            class="btn btn-sm"
            title="Ouvir os primeiros 4 segundos"
            [disabled]="loading() || (!mediaReady() && mode() === 'direct')"
            (click)="playStart()">
            <app-icon name="skip-back" [size]="12" />
            Início
          </button>
          <button
            type="button"
            class="btn btn-sm clip-preview-play"
            [disabled]="loading() || (!mediaReady() && mode() === 'direct')"
            (click)="togglePlay()">
            <app-icon [name]="playing() ? 'pause' : 'play'" [size]="12" />
            {{ playing() ? 'Pausar' : 'Play' }}
          </button>
          <button
            type="button"
            class="btn btn-sm"
            title="Ouvir os últimos 5 segundos"
            [disabled]="loading() || (!mediaReady() && mode() === 'direct')"
            (click)="playEnd()">
            <app-icon name="skip-forward" [size]="12" />
            Fim
          </button>
          <button
            type="button"
            class="btn btn-sm btn-ghost"
            style="margin-left: auto"
            [title]="muted() ? 'Ativar áudio' : 'Silenciar'"
            (click)="toggleMute()">
            <app-icon [name]="muted() ? 'volume-x' : 'volume'" [size]="13" />
          </button>
        </div>

        @if (stale() && mode() === 'fallback') {
          <button
            type="button"
            class="btn btn-sm"
            style="width: 100%; margin-top: 8px"
            [disabled]="loading()"
            (click)="triggerFallback()">
            <app-icon name="refresh" [size]="12" />
            Atualizar preview para {{ fmt(start) }} — {{ fmt(end) }}
          </button>
        }

        @if (firstLine || lastLine) {
          <div class="clip-preview-lines">
            @if (firstLine) {
              <div class="clip-preview-line" [title]="firstLine">
                <span class="clip-preview-tag">Abre:</span>
                <span class="clip-preview-text">“{{ firstLine }}”</span>
              </div>
            }
            @if (lastLine) {
              <div class="clip-preview-line" [title]="lastLine">
                <span class="clip-preview-tag">Fecha:</span>
                <span class="clip-preview-text">“{{ lastLine }}”</span>
              </div>
            }
          </div>
        }
      }
    </div>
  `,
})
export class ClipPreviewComponent implements OnChanges, OnDestroy {
  @Input() start = 0;
  @Input() end = 0;
  @Input() hasSource = false;
  @Input() sourceVersion = 0;
  @Input() segments: TranscriptSegment[] = [];

  @ViewChild('videoEl') videoRef?: ElementRef<HTMLVideoElement>;

  readonly mode = signal<'direct' | 'fallback'>('direct');
  readonly videoUrl = signal('');
  readonly loading = signal(false);
  readonly errorMsg = signal<string | null>(null);
  readonly mediaReady = signal(false);
  readonly playing = signal(false);
  readonly muted = signal(false);
  readonly relTime = signal(0);
  readonly stale = signal(false);

  private fallbackOrigin = 0;
  private stopAtAbs: number | null = null;
  private lastSourceVersion = -1;
  private fallbackTriedForRange = '';
  private genReqId = 0;

  constructor(private bridge: BridgeService) {}

  get duration(): number {
    return Math.max(0, this.end - this.start);
  }

  get absTime(): number {
    return this.start + this.relTime();
  }

  get firstLine(): string {
    const seg = this.matchingSegments[0];
    return seg ? seg.text.trim() : '';
  }

  get lastLine(): string {
    const list = this.matchingSegments;
    if (list.length === 0) return '';
    return list[list.length - 1].text.trim();
  }

  private get matchingSegments(): TranscriptSegment[] {
    if (!this.segments?.length || this.end <= this.start) return [];
    return this.segments.filter((s) => s.end > this.start && s.start < this.end && s.text.trim());
  }

  fmt(sec: number): string {
    return formatTime(Math.max(0, sec));
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (!this.hasSource) {
      this.videoUrl.set('');
      this.mediaReady.set(false);
      return;
    }

    if (changes['sourceVersion'] && this.sourceVersion !== this.lastSourceVersion) {
      this.lastSourceVersion = this.sourceVersion;
      this.mode.set('direct');
      this.errorMsg.set(null);
      this.stale.set(false);
      this.fallbackTriedForRange = '';
      this.mediaReady.set(false);
      void this.loadDirectSource(this.sourceVersion);
    }

    if (changes['start'] || changes['end']) {
      this.stopAtAbs = null;
      this.relTime.set(0);
      this.pauseVideo();
      if (this.mode() === 'fallback') {
        const rangeKey = `${this.start.toFixed(2)}:${this.end.toFixed(2)}`;
        if (rangeKey !== this.fallbackTriedForRange) {
          this.stale.set(true);
        }
      } else if (this.mediaReady()) {
        this.seekAbs(this.start);
      }
    }
  }

  ngOnDestroy(): void {
    this.genReqId++;
    this.pauseVideo();
  }

  private get video(): HTMLVideoElement | null {
    return this.videoRef?.nativeElement ?? null;
  }

  private pauseVideo(): void {
    const v = this.video;
    if (v && !v.paused) {
      v.pause();
    }
  }

  private seekAbs(absSec: number): void {
    const v = this.video;
    if (!v || !this.mediaReady()) return;
    const target =
      this.mode() === 'fallback'
        ? Math.max(0, absSec - this.fallbackOrigin)
        : Math.max(0, absSec);
    try {
      v.currentTime = target;
      this.relTime.set(Math.max(0, Math.min(this.duration, absSec - this.start)));
    } catch {
      // Ignore seek errors before buffer is ready.
    }
  }

  onLoadedMetadata(): void {
    this.mediaReady.set(true);
    this.errorMsg.set(null);
    this.seekAbs(this.start);
  }

  onTimeUpdate(): void {
    const v = this.video;
    if (!v) return;
    const absNow = this.mode() === 'fallback' ? this.fallbackOrigin + v.currentTime : v.currentTime;
    const rel = Math.max(0, Math.min(this.duration, absNow - this.start));
    this.relTime.set(rel);

    const limit = this.stopAtAbs !== null ? Math.min(this.end, this.stopAtAbs) : this.end;
    if (!v.paused && absNow >= limit - 0.03) {
      v.pause();
      this.stopAtAbs = null;
      this.relTime.set(Math.max(0, Math.min(this.duration, limit - this.start)));
    }
  }

  onEnded(): void {
    this.playing.set(false);
    this.stopAtAbs = null;
  }

  onSeek(event: Event): void {
    const val = Number((event.target as HTMLInputElement).value || 0);
    this.stopAtAbs = null;
    this.seekAbs(this.start + val);
  }

  togglePlay(): void {
    const v = this.video;
    if (!v || this.duration <= 0) return;
    if (!v.paused) {
      v.pause();
      this.stopAtAbs = null;
      return;
    }
    this.stopAtAbs = this.end;
    if (this.relTime() >= this.duration - 0.15) {
      this.seekAbs(this.start);
    } else {
      this.seekAbs(this.start + this.relTime());
    }
    void v.play().catch(() => {
      // Ignore autoplay rejections.
    });
  }

  playStart(): void {
    const v = this.video;
    if (!v || this.duration <= 0) return;
    this.stopAtAbs = Math.min(this.end, this.start + 4);
    this.seekAbs(this.start);
    void v.play().catch(() => {});
  }

  playEnd(): void {
    const v = this.video;
    if (!v || this.duration <= 0) return;
    const from = Math.max(this.start, this.end - 5);
    this.stopAtAbs = this.end;
    this.seekAbs(from);
    void v.play().catch(() => {});
  }

  toggleMute(): void {
    this.muted.update((m) => !m);
    const v = this.video;
    if (v) v.muted = this.muted();
  }

  private async loadDirectSource(version: number): Promise<void> {
    try {
      const base = await this.bridge.ensureMediaBaseUrl();
      if (this.lastSourceVersion !== version) return;
      if (!base) {
        await this.triggerFallback();
        return;
      }
      this.setVideoSource(`${base}/source?v=${version}`);
    } catch {
      if (this.lastSourceVersion === version) {
        await this.triggerFallback();
      }
    }
  }

  private setVideoSource(url: string): void {
    this.videoUrl.set(url);
    queueMicrotask(() => {
      const v = this.video;
      if (v) {
        v.load();
      }
    });
  }

  onVideoError(): void {
    if (this.loading() || !this.hasSource || !this.videoUrl()) return;
    const err = this.video?.error;
    const detail = err ? `código ${err.code}${err.message ? ': ' + err.message : ''}` : 'erro de mídia';
    this.bridge.appendLog(`Preview (${this.mode()}) falhou (${detail}).`, 'warn');
    if (this.mode() === 'direct' && this.duration > 0.1) {
      void this.triggerFallback();
      return;
    }
    this.errorMsg.set(`Não foi possível reproduzir este trecho (${detail}).`);
    this.mediaReady.set(false);
  }

  async triggerFallback(): Promise<void> {
    if (this.duration <= 0.1) return;
    const reqId = ++this.genReqId;
    const s = Math.max(0, this.start);
    const e = Math.max(s + 0.5, this.end);
    this.mode.set('fallback');
    this.loading.set(true);
    this.errorMsg.set(null);
    this.mediaReady.set(false);
    this.stale.set(false);
    this.fallbackOrigin = s;
    this.fallbackTriedForRange = `${this.start.toFixed(2)}:${this.end.toFixed(2)}`;

    try {
      const url = await this.bridge.generatePreview(s, e);
      if (reqId !== this.genReqId) return;
      this.setVideoSource(url);
    } catch (err) {
      if (reqId !== this.genReqId) return;
      this.bridge.appendLog(`Falha ao gerar preview rápido: ${String(err)}`, 'error');
      this.errorMsg.set(String(err));
    } finally {
      if (reqId === this.genReqId) {
        this.loading.set(false);
      }
    }
  }
}
