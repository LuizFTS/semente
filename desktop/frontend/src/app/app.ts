import { Component, HostListener, OnInit, computed, effect, signal, untracked } from '@angular/core';
import { TranscriptSegment } from './core/models/studio.models';
import { BridgeService } from './core/services/bridge.service';
import { isActive, opensByItself } from './core/utils/queue';
import { parseTime } from './core/utils/time';
import { EditorViewComponent } from './features/editor/editor-view';
import { EditorService } from './features/editor/editor.service';
import { PublishService } from './core/services/publish.service';
import { PublishViewComponent } from './features/publish/publish-view';
import { ProposalsViewComponent } from './features/proposals/proposals-view';
import { SettingsViewComponent } from './features/settings/settings-view';
import { SourceViewComponent } from './features/source/source-view';
import { TranscriptViewComponent } from './features/transcript/transcript-view';
import { IconComponent } from './shared/components/icon';
import { ProgressDockComponent } from './shared/components/progress-dock';
import { TitlebarComponent } from './shared/components/titlebar';
import { ToastStackComponent } from './shared/components/toast';

type TabKey = 'source' | 'proposals' | 'editor' | 'publish' | 'transcript' | 'settings';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [
    IconComponent,
    TitlebarComponent,
    ToastStackComponent,
    ProgressDockComponent,
    SourceViewComponent,
    ProposalsViewComponent,
    EditorViewComponent,
    PublishViewComponent,
    TranscriptViewComponent,
    SettingsViewComponent,
  ],
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App implements OnInit {
  readonly tab = signal<TabKey>('source');
  readonly showLogs = signal(true);
  /** The editor needs the room: there the console stays closed until asked for. */
  readonly editorLogs = signal(false);
  readonly compact = computed(() => this.tab() === 'editor' && this.bridge.proposals().length > 0);
  readonly tabs: { id: TabKey; label: string; icon: string }[] = [
    { id: 'source', label: 'Origem', icon: 'film' },
    { id: 'proposals', label: 'Propostas', icon: 'scissors' },
    { id: 'editor', label: 'Edição', icon: 'clapper' },
    { id: 'publish', label: 'Publicar', icon: 'send' },
    { id: 'transcript', label: 'Transcrição', icon: 'file-text' },
    { id: 'settings', label: 'Configurações', icon: 'sliders' },
  ];
  readonly sectionTitle = computed(() => this.tabs.find((t) => t.id === this.tab())!.label);

  source = '';
  /** Address put in the field by the app, not typed by the user. */
  private filled = '';
  rangeEnabled = false;
  rangeStart = '';
  rangeEnd = '';
  mode: 'auto' | 'manual' = 'auto';
  manualStart = '';
  manualEnd = '';

  constructor(
    public bridge: BridgeService,
    public editor: EditorService,
    public publish: PublishService
  ) {
    this.bridge.onProjectReady = (ready) => {
      if (ready.open) return; // already updated on screen
      const atSource = this.tab() === 'source';
      const show = opensByItself({
        busy: this.bridge.busy(),
        typing: atSource && !!this.source.trim() && this.source !== this.filled,
        editing: !!this.bridge.projectId(),
        atSource,
        othersInQueue: this.bridge.queue().some((i) => i.id !== ready.item && isActive(i)),
      });
      const found = ready.clips ? `${ready.clips} corte(s) para revisar` : 'nenhum trecho chegou à nota mínima';
      this.bridge.pushToast('ok', `“${ready.title}” está pronto: ${found}.${show ? '' : ' Abra em Origem.'}`);
      if (show) void this.bridge.openProject(ready.project);
    };
    // A project is ready: show the clips as they will be rendered.
    effect(() => {
      if (!this.bridge.projectOpened()) return;
      untracked(() => {
        if (!this.source.trim() || this.source === this.filled) this.source = this.bridge.analyzedSource();
        this.filled = this.bridge.analyzedSource();
        this.tab.set(this.bridge.proposals().length ? 'editor' : 'proposals');
      });
    });
  }

  ngOnInit(): void {
    this.bridge.init();
  }

  /** The window may be closed from outside the app (Alt+F4): save before that. */
  @HostListener('window:blur')
  @HostListener('window:beforeunload')
  saveNow(): void {
    void this.bridge.flushWork();
  }

  toggleLogs(): void {
    const logs = this.compact() ? this.editorLogs : this.showLogs;
    logs.update((v) => !v);
  }

  async browseVideo(): Promise<void> {
    const p = await this.bridge.pickVideo();
    if (p) this.source = p;
  }

  async runAnalyze(): Promise<void> {
    if (!this.source.trim()) {
      this.bridge.pushToast('err', 'Informe uma URL do YouTube ou escolha um vídeo local.');
      return;
    }
    const manual =
      this.mode === 'manual' ? { start: this.manualStart.trim(), end: this.manualEnd.trim() } : null;
    if (this.mode === 'manual' && (!manual?.start || !manual?.end)) {
      this.bridge.pushToast('err', 'No modo manual, preencha os tempos de início e fim.');
      return;
    }
    const range =
      this.rangeEnabled && (this.rangeStart.trim() || this.rangeEnd.trim())
        ? { start: this.rangeStart.trim(), end: this.rangeEnd.trim() }
        : null;
    if (range) {
      try {
        const rs = range.start ? parseTime(range.start) : null;
        const re = range.end ? parseTime(range.end) : null;
        if (rs !== null && re !== null && re <= rs) {
          this.bridge.pushToast('err', 'O fim do período deve ser maior que o início.');
          return;
        }
      } catch (err) {
        this.bridge.pushToast('err', String(err));
        return;
      }
    }
    if (await this.bridge.analyze(this.source.trim(), manual, range)) {
      // Free for the next one: times of this video make no sense in another.
      this.source = '';
      this.manualStart = this.manualEnd = this.rangeStart = this.rangeEnd = '';
      this.rangeEnabled = false;
      this.mode = 'auto';
    }
  }

  /** New clip from a line of the transcript, as long as the limits in the settings allow. */
  createClip(seg: TranscriptSegment): void {
    const wanted = seg.start + this.bridge.settings().max_seconds;
    const last = this.bridge
      .transcriptSegments()
      .filter((s) => s.start >= seg.start && s.end <= wanted)
      .at(-1);
    this.editor.addClip(seg.start, last?.end ?? wanted, seg.text.trim().slice(0, 60));
    this.tab.set('editor');
  }

  openTranscriptDir(): void {
    this.bridge.openFolder(this.bridge.transcriptFile() || this.bridge.outputDir());
  }
}
