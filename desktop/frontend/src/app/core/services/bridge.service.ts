import { Injectable, NgZone, computed, signal } from '@angular/core';
import { ToastItem } from '../../shared/components/toast';
import { EditPlan, ProjectSummary, QueueItem, ReadyProject, Translation, VideoInfo } from '../models/plan.models';
import {
  AppInfo,
  ClipItem,
  LogEntry,
  ProgressEvent,
  Settings,
  SubtitleStyle,
  TranscriptSegment,
  VideoGrade,
  defaultSettings,
  toClipItem,
} from '../models/studio.models';

import { exportName } from '../utils/projects';
import { currentItem, isActive } from '../utils/queue';

export interface RenderItem {
  clip: ClipItem;
  plan: EditPlan | null;
}

export interface AiCheck {
  ok: boolean;
  message: string;
  models: string[];
  seconds: number;
  base_url?: string;
}

export interface UpdateInfo {
  version: string;
  notes: string;
}

interface AnalyzedData {
  project?: string;
  title?: string;
  opened?: boolean;
  duration?: number;
  video?: VideoInfo;
  transcript_file?: string;
  source?: { original?: string; path?: string; title?: string };
  segments?: Array<{ start: number; end: number; text: string }>;
  proposals?: Array<Partial<ClipItem>>;
  others?: Array<Partial<ClipItem>>;
  plans?: Record<string, EditPlan>;
}

declare global {
  interface Window {
    go?: {
      main?: {
        App?: {
          GetAppInfo(): Promise<AppInfo>;
          Invoke(cmd: string, payload: Record<string, unknown>): Promise<Record<string, unknown>>;
          DefaultOutputDir(): Promise<string>;
          Render(req: unknown): Promise<void>;
          Translate(req: unknown): Promise<void>;
          UpdateTranscript(edits: Array<{ index: number; text: string }>): Promise<void>;
          ExportProject(project: string, path: string): Promise<void>;
          ImportProject(path: string): Promise<void>;
          PickExportFile(name: string): Promise<string>;
          PickProjectFile(): Promise<string>;
          Cancel(): Promise<void>;
          PickVideoFile(): Promise<string>;
          PickFolder(current: string): Promise<string>;
          PickFontFile(): Promise<string>;
          PickClientFile(): Promise<string>;
          OpenFolder(path: string): Promise<void>;
          GeneratePreview(start: number, end: number): Promise<string>;
          GetMediaBaseURL(): Promise<string>;
          GetUpdate(): Promise<UpdateInfo | null>;
          RestartToUpdate(): Promise<void>;
        };
      };
    };
    runtime?: {
      EventsOn(name: string, cb: (...data: unknown[]) => void): () => void;
      BrowserOpenURL(url: string): void;
    };
  }
}

@Injectable({ providedIn: 'root' })
export class BridgeService {
  readonly ready = signal(false);
  /** A job of the editor is running: render, translation, export. The queue doesn't count. */
  readonly busy = signal(false);
  readonly queue = signal<QueueItem[]>([]);
  readonly queueActive = computed(() => this.queue().some(isActive));
  /** What the progress bar shows: the job of the editor, or else the queue. */
  readonly current = computed(() => (this.busy() ? null : currentItem(this.queue())));
  readonly shownStatus = computed(() => {
    const item = this.current();
    return item ? `${item.title}: ${item.status}` : this.status();
  });
  readonly shownProgress = computed<ProgressEvent>(() => this.current() ?? this.progress());
  readonly encoder = signal('detectando...');
  readonly version = signal('');
  /** Optional engines found on this computer, by the name used in the settings. */
  readonly optional = signal<Record<string, boolean>>({});
  /** New version already downloaded, waiting for a restart. */
  readonly update = signal<UpdateInfo | null>(null);
  readonly updating = signal(false);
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
  /** Graded, but below the minimum score: not suggested, the user can still add them. */
  readonly others = signal<ClipItem[]>([]);
  readonly transcriptSegments = signal<TranscriptSegment[]>([]);
  readonly transcriptFile = signal('');
  readonly videoDuration = signal(0);
  readonly settings = signal<Settings>(defaultSettings());
  readonly outputDir = signal('');
  readonly projectId = signal('');
  readonly projectTitle = signal('');
  readonly projects = signal<ProjectSummary[]>([]);
  readonly video = signal<VideoInfo | null>(null);
  readonly plans = signal<Record<string, EditPlan>>({});
  /** Bumped when a project is ready, so the app can show it. */
  readonly projectOpened = signal(0);
  /** Plain callback so rapid consecutive `translated` events are never coalesced by a signal. */
  onTranslated?: (clipId: string, translation: Translation) => void;
  /** An analysis finished; the app decides whether to show it right away. */
  onProjectReady?: (ready: ReadyProject) => void;
  readonly saveState = signal<'saved' | 'saving' | 'error'>('saved');
  readonly analyzedSource = signal('');
  readonly sourcePath = signal('');
  readonly sourceVersion = signal(0);
  readonly mediaBaseUrl = signal('');

  private settingsLoaded = false;
  private settingsTimer?: ReturnType<typeof setTimeout>;
  private workTimer?: ReturnType<typeof setTimeout>;
  private transcriptTimer?: ReturnType<typeof setTimeout>;
  /** Corrections on their way to the engine, and who waits for them. */
  private sentTexts = new Map<number, string>();
  private transcriptStored?: () => void;
  private readonly changedPlans = new Set<string>();
  private unsubs: Array<() => void> = [];
  private listenersReady = false;
  /** Project just imported, opened as soon as the job is over. */
  private openWhenFree = '';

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
        rt.EventsOn('update:ready', (raw) => this.zone.run(() => this.update.set(raw as UpdateInfo))),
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
        rt.EventsOn('bridge:notice', (raw) => {
          const evt = (raw || {}) as { message?: string };
          this.zone.run(() => this.pushToast('err', evt.message || ''));
        }),
        rt.EventsOn('bridge:queue', (raw) => {
          const items = (raw as { items?: QueueItem[] })?.items || [];
          this.zone.run(() => this.setQueue(items));
        }),
        rt.EventsOn('bridge:project_ready', (raw) => {
          const evt = (raw || {}) as { id?: string; data?: Omit<ReadyProject, 'item'> };
          this.zone.run(() => {
            if (evt.data) this.onProjectReady?.({ ...evt.data, item: evt.id || '' });
          });
        }),
        rt.EventsOn('bridge:analyzed', (raw) => {
          const evt = (raw || {}) as { data?: AnalyzedData };
          this.zone.run(() => {
            if (evt.data) this.showProject(evt.data);
          });
        }),
        rt.EventsOn('bridge:clip_rendered', (raw) => {
          const evt = (raw || {}) as { data?: { id?: string; path?: string } };
          this.zone.run(() => {
            const { id, path } = evt.data || {};
            this.proposals.update((list) => list.map((c) => (c.id === id ? { ...c, rendered: path || '' } : c)));
          });
        }),
        rt.EventsOn('bridge:translated', (raw) => {
          const evt = (raw || {}) as { data?: { clip_id?: string; translation?: Translation } };
          const { clip_id, translation } = evt.data || {};
          if (clip_id && translation) {
            this.zone.run(() => this.onTranslated?.(clip_id, translation));
          }
        }),
        rt.EventsOn('bridge:transcript_updated', (raw) => {
          const evt = (raw || {}) as { data?: { count?: number; plans?: Record<string, EditPlan> } };
          this.zone.run(() => {
            if (evt.data?.plans) this.plans.update((p) => ({ ...p, ...evt.data!.plans }));
            const sent = this.sentTexts;
            this.sentTexts = new Map();
            this.transcriptSegments.update((list) =>
              list.map((s) => (sent.has(s.index) ? { ...s, savedText: sent.get(s.index)! } : s))
            );
            this.transcriptStored?.();
          });
        }),
        rt.EventsOn('bridge:rendered', (raw) => {
          const evt = (raw || {}) as { data?: { paths?: string[] } };
          this.zone.run(() => {
            const paths = evt.data?.paths || [];
            const msg = `Pronto: ${paths.length} vídeo(s) salvo(s).`;
            this.success.set(msg);
            this.pushToast('ok', msg);
            this.appendLog(paths.join('\n'));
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
            void this.loadProjects();
            const imported = this.openWhenFree;
            this.openWhenFree = '';
            if (imported) void this.openProject(imported);
          });
        }),
        rt.EventsOn('bridge:exported', (raw) => {
          const path = (raw as { data?: { path?: string } })?.data?.path || '';
          this.zone.run(() => {
            this.pushToast('ok', `Projeto exportado: ${path}`);
            void this.openFolder(path);
          });
        }),
        rt.EventsOn('bridge:imported', (raw) => {
          const id = (raw as { data?: { project?: string } })?.data?.project || '';
          this.zone.run(() => (this.openWhenFree = id));
        })
      );
    }

    this.loadInitialData();
    // The download may have finished before this page was listening.
    void this.api?.GetUpdate().then((found) => found && this.update.set(found));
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
        this.optional.set(info.optional ?? {});
      }
      const defOut = await this.api.DefaultOutputDir();
      if (defOut && !this.outputDir()) this.outputDir.set(defOut);
      if (this.api.GetMediaBaseURL) {
        const base = await this.api.GetMediaBaseURL();
        if (base) this.mediaBaseUrl.set(base);
      }
      if (this.ready() && !this.settingsLoaded) {
        const loaded = await this.invoke<Partial<Settings>>('get_settings');
        if (loaded.backend) {
          this.settings.set(this.mergeSettings(loaded));
          this.settingsLoaded = true;
        }
        this.setQueue((await this.invoke<{ items: QueueItem[] }>('queue')).items);
        await this.loadProjects();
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

  // --- Requests ------------------------------------------------------------------------------

  /** Quick request to the engine. Rejects with a readable message. */
  async invoke<T>(cmd: string, payload: Record<string, unknown> = {}): Promise<T> {
    if (!this.api) throw new Error('O engine não está disponível.');
    try {
      return (await this.api.Invoke(cmd, payload)) as T;
    } catch (err) {
      throw new Error(typeof err === 'string' ? err : ((err as Error)?.message ?? String(err)));
    }
  }

  // --- Settings ------------------------------------------------------------------------------

  /** Change global settings; saved automatically. */
  set(patch: Partial<Settings>): void {
    this.settings.update((s) => ({ ...s, ...patch }));
    if (!this.settingsLoaded) return;
    clearTimeout(this.settingsTimer);
    this.settingsTimer = setTimeout(() => {
      this.invoke('save_settings', { settings: this.settings() }).catch((err) =>
        this.pushToast('err', `As configurações não foram salvas: ${err.message}`)
      );
    }, 500);
  }

  setSubtitles(patch: Partial<SubtitleStyle>): void {
    this.set({ subtitles: { ...this.settings().subtitles, ...patch } });
  }

  setGrade(patch: Partial<VideoGrade>): void {
    this.set({ grade: { ...this.settings().grade, ...patch } });
  }

  async resetSettings(): Promise<void> {
    try {
      clearTimeout(this.settingsTimer);
      this.settings.set(this.mergeSettings(await this.invoke<Partial<Settings>>('reset_settings')));
      this.pushToast('ok', 'Configurações restauradas a partir do .env.');
    } catch (err) {
      this.pushToast('err', (err as Error).message);
    }
  }

  testAi(): Promise<AiCheck> {
    return this.invoke<AiCheck>('test_ai', { settings: this.settings() });
  }

  async listVoices(language: string, engine: string): Promise<{ id: string; label: string }[]> {
    const r = await this.invoke<{ voices: { id: string; label: string }[] }>('list_voices', {
      language,
      engine,
      settings: this.settings(),
    });
    return r.voices;
  }

  testVoice(language: string, engine: string, voice: string): Promise<{ ok: boolean; message: string; file: string }> {
    return this.invoke<{ ok: boolean; message: string; file: string }>('test_voice', {
      language,
      engine,
      voice,
      settings: this.settings(),
    });
  }

  // --- Projects ------------------------------------------------------------------------------

  async loadProjects(): Promise<void> {
    try {
      this.projects.set((await this.invoke<{ projects: ProjectSummary[] }>('list_projects')).projects);
    } catch (err) {
      this.appendLog((err as Error).message, 'warn');
    }
  }

  private setQueue(items: QueueItem[]): void {
    const before = this.queue();
    this.queue.set(items);
    // A project was created, got its video, stopped or finished: the list has news.
    const key = (list: QueueItem[]): string => list.map((i) => i.id + i.state).join();
    if (key(before) !== key(items)) void this.loadProjects();
  }

  async renameProject(id: string, name: string): Promise<void> {
    try {
      this.projects.set((await this.invoke<{ projects: ProjectSummary[] }>('rename_project', { project: id, name })).projects);
      if (id === this.projectId()) this.projectTitle.set(this.projects().find((p) => p.id === id)?.title ?? name);
    } catch (err) {
      this.pushToast('err', `O nome não foi salvo: ${(err as Error).message}`);
    }
  }

  /** The first time, an older project takes some seconds to have its captions aligned. */
  async openProject(id: string): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    try {
      await this.flushWork();
      await this.invoke('open_project', { project: id });
    } catch (err) {
      this.pushToast('err', (err as Error).message);
    } finally {
      this.busy.set(false);
    }
  }

  async continueProject(p: ProjectSummary): Promise<void> {
    if (p.request) await this.analyze(p.request.source, p.request.manual, p.request.range);
  }

  async exportProject(p: ProjectSummary): Promise<void> {
    const path = this.api ? await this.api.PickExportFile(exportName(p.title)) : '';
    if (!path) return;
    await this.flushWork();
    await this.startJob('Exportando o projeto...', 'project', () => this.api!.ExportProject(p.id, path));
  }

  async importProject(): Promise<void> {
    const path = this.api ? await this.api.PickProjectFile() : '';
    if (path) await this.startJob('Importando o projeto...', 'project', () => this.api!.ImportProject(path));
  }

  async deleteProject(id: string): Promise<void> {
    try {
      const r = await this.invoke<{ projects: ProjectSummary[]; restored: string }>('delete_project', { project: id });
      this.projects.set(r.projects);
      this.pushToast('ok', r.restored ? `Projeto apagado. O vídeo voltou para ${r.restored}` : 'Projeto apagado.');
    } catch (err) {
      this.pushToast('err', (err as Error).message);
    }
  }

  private showProject(d: AnalyzedData): void {
    clearTimeout(this.workTimer);
    this.changedPlans.clear();
    this.projectId.set(d.project || '');
    this.projectTitle.set(d.title || d.source?.title || '');
    this.video.set(d.video || null);
    this.videoDuration.set(Number(d.duration || 0));
    this.transcriptFile.set(d.transcript_file || '');
    this.analyzedSource.set(d.source?.original || '');
    this.sourcePath.set(d.source?.path || '');
    this.sourceVersion.update((v) => v + 1);
    this.transcriptSegments.set(
      (d.segments || []).map((seg, index) => ({
        index,
        start: Number(seg.start || 0),
        end: Number(seg.end || 0),
        text: String(seg.text || ''),
        originalText: String(seg.text || ''),
        savedText: String(seg.text || ''),
      }))
    );
    this.plans.set(d.plans || {});
    const clips = (d.proposals || []).map(toClipItem);
    this.proposals.set(clips);
    this.others.set((d.others || []).map(toClipItem));
    this.saveState.set('saved');
    this.projectOpened.update((v) => v + 1);
    if (!d.opened) {
      const msg = clips.length
        ? `${clips.length} corte(s) pronto(s) para revisão.`
        : this.others().length
          ? 'Nenhum trecho chegou à nota mínima. Veja os avaliados em Propostas.'
          : 'Transcrição concluída. Adicione um trecho manual em Propostas.';
      this.success.set(msg);
      this.pushToast('ok', msg);
    }
    void this.loadProjects();
  }

  /** Change the clip list and save it. */
  updateClips(change: (list: ClipItem[]) => ClipItem[]): void {
    this.proposals.update(change);
    this.scheduleSave();
  }

  /** Suggest a clip that was left out by its score. */
  promote(id: string): void {
    const clip = this.others().find((c) => c.id === id);
    if (!clip) return;
    this.others.update((list) => list.filter((c) => c.id !== id));
    // Chosen by hand: a new analysis must keep it.
    this.updateClips((list) => [...list, { ...clip, selected: true, edited: true }]);
  }

  setPlan(id: string, plan: EditPlan): void {
    this.plans.update((p) => ({ ...p, [id]: plan }));
    this.changedPlans.add(id);
    this.scheduleSave();
  }

  dropPlan(id: string): void {
    this.plans.update(({ [id]: _removed, ...rest }) => rest);
    this.changedPlans.add(id);
    this.scheduleSave();
  }

  private scheduleSave(): void {
    if (!this.projectId()) return;
    this.saveState.set('saving');
    clearTimeout(this.workTimer);
    this.workTimer = setTimeout(() => void this.flushWork(), 600);
  }

  async restartToUpdate(): Promise<void> {
    this.updating.set(true);
    try {
      await this.flushWork();
      await this.api?.RestartToUpdate();
    } catch (err) {
      this.updating.set(false);
      this.pushToast('err', String((err as Error)?.message ?? err));
    }
  }

  openUrl(url: string): void {
    window.runtime?.BrowserOpenURL(url);
  }

  async flushWork(): Promise<void> {
    await this.flushTranscript();
    clearTimeout(this.workTimer);
    const project = this.projectId();
    if (!project || this.saveState() === 'saved') return;
    const ids = [...this.changedPlans];
    this.changedPlans.clear();
    const plans = Object.fromEntries(ids.map((id) => [id, this.plans()[id] ?? null]));
    try {
      await this.invoke('save_work', { project, clips: this.proposals(), others: this.others(), plans });
      if (!this.changedPlans.size) this.saveState.set('saved');
    } catch (err) {
      ids.forEach((id) => this.changedPlans.add(id));
      this.saveState.set('error');
      this.appendLog(`Não foi possível salvar o projeto: ${(err as Error).message}`, 'error');
    }
  }

  // --- Jobs ----------------------------------------------------------------------------------

  /** Put an analysis in the queue. False if it was refused. */
  async analyze(
    source: string,
    manual: { start: string; end: string } | null,
    range: { start: string; end: string } | null = null
  ): Promise<boolean> {
    this.error.set(null);
    this.success.set(null);
    try {
      await this.invoke('enqueue', { source, output_dir: this.outputDir(), settings: this.settings(), manual, range });
      return true;
    } catch (err) {
      this.pushToast('err', (err as Error).message);
      return false;
    }
  }

  async retryQueued(id: string): Promise<void> {
    await this.invoke('queue_retry', { item: id }).catch((err) => this.pushToast('err', err.message));
  }

  /** Cancel an analysis, or dismiss one that failed. */
  async removeQueued(id: string): Promise<void> {
    await this.invoke('queue_remove', { item: id }).catch((err) => this.pushToast('err', err.message));
  }

  async render(items: RenderItem[]): Promise<void> {
    await this.flushWork();
    await this.startJob('Preparando renderização...', 'render', () =>
      this.api!.Render({ items, output_dir: this.outputDir(), settings: this.settings() })
    );
  }

  async translate(items: RenderItem[]): Promise<void> {
    await this.flushWork();
    await this.startJob('Traduzindo...', 'translate', () =>
      this.api!.Translate({ items, settings: this.settings() })
    );
  }

  private async startJob(status: string, stage: string, run: () => Promise<void>): Promise<void> {
    if (!this.api) return;
    this.error.set(null);
    this.success.set(null);
    this.busy.set(true);
    this.status.set(status);
    this.progress.set({ stage, percent: 0, detail: '', indeterminate: false });
    try {
      await run();
    } catch (err) {
      this.busy.set(false);
      this.pushToast('err', String(err));
    }
  }

  /** Correct the transcript; saved automatically after a moment without typing. */
  editTranscript(change: (list: TranscriptSegment[]) => TranscriptSegment[]): void {
    this.transcriptSegments.update(change);
    clearTimeout(this.transcriptTimer);
    this.transcriptTimer = setTimeout(() => void this.flushTranscript(), 1200);
  }

  async flushTranscript(): Promise<void> {
    clearTimeout(this.transcriptTimer);
    if (!this.api) return;
    if (this.sentTexts.size) {
      // One at a time: the engine rebuilds the captions after each correction.
      this.transcriptTimer = setTimeout(() => void this.flushTranscript(), 400);
      return;
    }
    const edits = this.transcriptSegments()
      .filter((s) => s.text !== s.savedText)
      .map((s) => ({ index: s.index, text: s.text }));
    if (!edits.length) return;
    this.sentTexts = new Map(edits.map((e) => [e.index, e.text]));
    const stored = new Promise<void>((done) => {
      this.transcriptStored = done;
      setTimeout(done, 5000);
    });
    try {
      await this.api.UpdateTranscript(edits);
      await stored;
    } catch (err) {
      this.sentTexts = new Map();
      this.pushToast('err', `A correção da transcrição não foi salva: ${err}`);
    }
  }

  async cancel(): Promise<void> {
    if (!this.api) return;
    const item = this.current();
    if (item) await this.removeQueued(item.id);
    else await this.api.Cancel();
  }

  async pickVideo(): Promise<string> {
    return this.api ? this.api.PickVideoFile() : '';
  }

  async pickOutputDir(): Promise<void> {
    const dir = this.api ? await this.api.PickFolder(this.outputDir()) : '';
    if (dir) this.outputDir.set(dir);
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
