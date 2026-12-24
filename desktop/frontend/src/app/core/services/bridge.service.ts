import { Injectable, NgZone, signal } from '@angular/core';
import { ToastItem } from '../../shared/components/toast';
import {
  AppInfo,
  ClipItem,
  LogEntry,
  ProgressEvent,
  Settings,
  TranscriptSegment,
  defaultSettings,
} from '../models/studio.models';

declare global {
  interface Window {
    go?: {
      main?: {
        App?: {
          GetAppInfo(): Promise<AppInfo>;
          GetSettings(): Promise<Settings>;
          DefaultOutputPath(): Promise<string>;
          Analyze(req: unknown): Promise<void>;
          Render(req: unknown): Promise<void>;
          UpdateTranscript(edits: Array<{ index: number; text: string }>): Promise<void>;
          Cancel(): Promise<void>;
          PickVideoFile(): Promise<string>;
          PickSaveFile(defaultName: string): Promise<string>;
          PickFontFile(): Promise<string>;
          OpenFolder(path: string): Promise<void>;
          GeneratePreview(start: number, end: number): Promise<string>;
          GetMediaBaseURL(): Promise<string>;
        };
      };
    };
    runtime?: {
      EventsOn(name: string, cb: (...data: unknown[]) => void): () => void;
    };
  }
}

@Injectable({ providedIn: 'root' })
export class BridgeService {
  readonly ready = signal(false);
  readonly busy = signal(false);
  readonly encoder = signal('detectando...');
  readonly version = signal('0.2.0');
  readonly ffmpegAvailable = signal(true);
  readonly status = signal('Pronto');
  readonly progress = signal<ProgressEvent>({
    stage: '',
    percent: 0,
    detail: '',
    indeterminate: false,
  });
  readonly logs = signal<LogEntry[]>([]);
  readonly toasts = signal<ToastItem[]>([]);
  readonly error = signal<string | null>(null);
  readonly success = signal<string | null>(null);
  private nextToastId = 1;

  readonly proposals = signal<ClipItem[]>([]);
  readonly transcriptLines = signal<string[]>([]);
  readonly transcriptSegments = signal<TranscriptSegment[]>([]);
  readonly transcriptFile = signal('');
  readonly videoDuration = signal(0);
  readonly settings = signal<Settings>(defaultSettings());
  readonly defaultOutput = signal('output/short_con_subs.mp4');
  readonly analyzedSource = signal('');
  readonly sourcePath = signal('');
  readonly sourceVersion = signal(0);
  readonly mediaBaseUrl = signal('');

  private unsubs: Array<() => void> = [];
  private listenersReady = false;

  constructor(private zone: NgZone) {}

  private get api() {
    return window.go?.main?.App;
  }

  init(): void {
    if (this.listenersReady) return;
    this.listenersReady = true;

    const rt = window.runtime;
    if (rt?.EventsOn) {
      this.unsubs.push(
        rt.EventsOn('bridge:ready', (raw) => {
          const evt = (raw || {}) as Record<string, unknown>;
          this.zone.run(() => {
            this.ready.set(true);
            if (typeof evt['encoder'] === 'string') this.encoder.set(evt['encoder']);
            if (typeof evt['version'] === 'string') this.version.set(evt['version']);
            if (typeof evt['ffmpeg'] === 'boolean') this.ffmpegAvailable.set(evt['ffmpeg']);
            this.loadInitialData();
          });
        }),
        rt.EventsOn('bridge:status', (raw) => {
          const evt = (raw || {}) as { message?: string };
          this.zone.run(() => {
            if (evt.message) this.status.set(evt.message);
          });
        }),
        rt.EventsOn('bridge:progress', (raw) => {
          const evt = (raw || {}) as Partial<ProgressEvent>;
          this.zone.run(() => {
            this.progress.set({
              stage: evt.stage || '',
              percent: Number(evt.percent || 0),
              detail: evt.detail || '',
              indeterminate: Boolean(evt.indeterminate),
            });
          });
        }),
        rt.EventsOn('bridge:log', (raw) => {
          const evt = (raw || {}) as { level?: string; message?: string };
          this.zone.run(() => {
            if (evt.message) {
              this.appendLog(evt.message, evt.level || 'info');
            }
          });
        }),
        rt.EventsOn('bridge:analyzed', (raw) => {
          const evt = (raw || {}) as {
            data?: {
              duration?: number;
              transcript_file?: string;
              formatted_transcript?: string;
              source?: { original?: string; path?: string };
              proposals?: Array<Partial<ClipItem>>;
            };
          };
          this.zone.run(() => {
            const d = evt.data;
            if (!d) return;
            this.videoDuration.set(Number(d.duration || 0));
            this.transcriptFile.set(d.transcript_file || '');
            this.analyzedSource.set(d.source?.original || '');
            this.sourcePath.set(d.source?.path || '');
            this.sourceVersion.update((v) => v + 1);
            const text = d.formatted_transcript || '';
            this.transcriptLines.set(text ? text.split('\n') : []);
            const rawSegs = (d as { segments?: Array<{ start: number; end: number; text: string }> }).segments || [];
            this.transcriptSegments.set(
              rawSegs.map((seg, index) => ({
                index,
                start: Number(seg.start || 0),
                end: Number(seg.end || 0),
                text: String(seg.text || ''),
                originalText: String(seg.text || ''),
              }))
            );
            const clips: ClipItem[] = (d.proposals || []).map((c) => ({
              selected: true,
              start: Number(c.start || 0),
              end: Number(c.end || 0),
              title: String(c.title || ''),
              reason: String(c.reason || ''),
              score: Number(c.score || 0),
              description: String(c.description || ''),
              hashtags: Array.isArray(c.hashtags) ? c.hashtags.map(String) : [],
            }));
            this.proposals.set(clips);
            const msg =
              clips.length > 0
                ? `${clips.length} trecho(s) pronto(s) para revisão.`
                : 'Transcrição concluída. Adicione um trecho manual em Propostas.';
            this.success.set(msg);
            this.pushToast('ok', msg);
          });
        }),
        rt.EventsOn('bridge:transcript_updated', (raw) => {
          const evt = (raw || {}) as { data?: { count?: number } };
          this.zone.run(() => {
            const count = Number(evt.data?.count || 0);
            this.transcriptSegments.update((list) =>
              list.map((s) => ({ ...s, originalText: s.text }))
            );
            this.pushToast('ok', `Transcrição atualizada (${count} trecho(s) salvo(s)).`);
          });
        }),
        rt.EventsOn('bridge:rendered', (raw) => {
          const evt = (raw || {}) as { data?: { paths?: string[] } };
          this.zone.run(() => {
            const paths = evt.data?.paths || [];
            const msg = `Renderização concluída: ${paths.length} vídeo(s) salvo(s).`;
            this.success.set(msg);
            this.pushToast('ok', msg);
          });
        }),
        rt.EventsOn('bridge:error', (raw) => {
          const evt = (raw || {}) as { message?: string };
          this.zone.run(() => {
            const msg = evt.message || 'Erro desconhecido.';
            this.error.set(msg);
            this.pushToast('err', msg);
            this.status.set('Erro');
            this.appendLog(`ERRO: ${msg}`, 'error');
            this.progress.set({ stage: '', percent: 0, detail: '', indeterminate: false });
          });
        }),
        rt.EventsOn('bridge:done', () => {
          this.zone.run(() => {
            this.busy.set(false);
          });
        })
      );
    }

    this.loadInitialData();
  }

  private async loadInitialData(): Promise<void> {
    if (!this.api) return;
    try {
      const info = await this.api.GetAppInfo();
      if (info.ready) {
        this.ready.set(true);
        if (info.encoder) this.encoder.set(info.encoder);
        if (info.version) this.version.set(info.version);
        this.ffmpegAvailable.set(info.ffmpeg);
      }
      const defOut = await this.api.DefaultOutputPath();
      if (defOut) this.defaultOutput.set(defOut);
      if (this.api.GetMediaBaseURL) {
        const base = await this.api.GetMediaBaseURL();
        if (base) this.mediaBaseUrl.set(base);
      }
      if (this.ready()) {
        const loaded = await this.api.GetSettings();
        if (loaded && loaded.backend) {
          this.settings.set(this.mergeSettings(loaded));
        }
      }
    } catch {
      // Wait for bridge:ready event
    }
  }

  private mergeSettings(loaded: Partial<Settings>): Settings {
    const base = defaultSettings();
    return {
      ...base,
      ...loaded,
      subtitles: { ...base.subtitles, ...(loaded.subtitles || {}) },
      grade: { ...base.grade, ...(loaded.grade || {}) },
    };
  }

  async reloadSettings(): Promise<void> {
    if (!this.api) return;
    try {
      const loaded = await this.api.GetSettings();
      this.settings.set(this.mergeSettings(loaded));
      this.appendLog('Configurações recarregadas do .env.', 'info');
    } catch (err) {
      this.error.set(String(err));
    }
  }

  async analyze(
    source: string,
    output: string,
    manual: { start: string; end: string } | null,
    range: { start: string; end: string } | null = null
  ): Promise<void> {
    if (!this.api) return;
    this.error.set(null);
    this.success.set(null);
    this.busy.set(true);
    this.status.set('Iniciando análise...');
    this.progress.set({ stage: 'download', percent: 0, detail: '', indeterminate: false });
    try {
      await this.api.Analyze({
        source,
        output,
        settings: this.settings(),
        manual,
        range,
      });
    } catch (err) {
      this.busy.set(false);
      this.error.set(String(err));
    }
  }

  async render(clips: ClipItem[], output: string): Promise<void> {
    if (!this.api) return;
    this.error.set(null);
    this.success.set(null);
    this.busy.set(true);
    this.status.set('Preparando renderização...');
    this.progress.set({ stage: 'render', percent: 0, detail: '', indeterminate: false });
    try {
      await this.api.Render({
        clips: clips.map((c) => ({
          start: c.start,
          end: c.end,
          title: c.title,
          reason: c.reason,
          score: c.score,
          description: c.description,
          hashtags: c.hashtags,
        })),
        output,
        settings: this.settings(),
      });
    } catch (err) {
      this.busy.set(false);
      this.error.set(String(err));
    }
  }

  async saveTranscriptEdits(edits: Array<{ index: number; text: string }>): Promise<void> {
    if (!this.api || edits.length === 0) return;
    try {
      await this.api.UpdateTranscript(edits);
    } catch (err) {
      this.pushToast('err', String(err));
    }
  }

  async cancel(): Promise<void> {
    if (!this.api) return;
    await this.api.Cancel();
  }

  async pickVideo(): Promise<string> {
    return this.api ? this.api.PickVideoFile() : '';
  }

  async pickSave(defaultName: string): Promise<string> {
    return this.api ? this.api.PickSaveFile(defaultName) : '';
  }

  async pickFont(): Promise<string> {
    return this.api ? this.api.PickFontFile() : '';
  }

  async openFolder(path: string): Promise<void> {
    if (this.api) await this.api.OpenFolder(path);
  }

  async generatePreview(start: number, end: number): Promise<string> {
    if (!this.api?.GeneratePreview) {
      throw new Error('Preview não disponível neste ambiente.');
    }
    return this.api.GeneratePreview(start, end);
  }

  async ensureMediaBaseUrl(): Promise<string> {
    const existing = this.mediaBaseUrl();
    if (existing) return existing;
    if (!this.api?.GetMediaBaseURL) return '';
    const base = await this.api.GetMediaBaseURL();
    if (base) this.mediaBaseUrl.set(base);
    return base;
  }

  appendLog(message: string, level = 'info'): void {
    const time = new Date().toLocaleTimeString('pt-BR', { hour12: false });
    this.logs.update((list) => [...list.slice(-300), { time, level, message }]);
  }

  clearLogs(): void {
    this.logs.set([]);
  }

  pushToast(kind: ToastItem['kind'], message: string): void {
    const id = this.nextToastId++;
    this.toasts.update((list) => [...list.slice(-3), { id, kind, message }]);
    setTimeout(() => this.dismissToast(id), kind === 'err' ? 6500 : 4000);
  }

  dismissToast(id: number): void {
    this.toasts.update((list) => list.filter((t) => t.id !== id));
  }
}
