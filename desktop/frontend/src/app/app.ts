import { Component, OnInit, computed, effect, signal } from '@angular/core';
import { TranscriptSegment } from './core/models/studio.models';
import { BridgeService } from './core/services/bridge.service';
import { formatTime, parseTime } from './core/utils/time';
import { ProposalsViewComponent } from './features/proposals/proposals-view';
import { SettingsViewComponent } from './features/settings/settings-view';
import { StudioViewComponent } from './features/studio/studio-view';
import { TranscriptViewComponent } from './features/transcript/transcript-view';
import { IconComponent } from './shared/components/icon';
import { ProgressDockComponent } from './shared/components/progress-dock';
import { TitlebarComponent } from './shared/components/titlebar';
import { ToastStackComponent } from './shared/components/toast';

type TabKey = 'studio' | 'proposals' | 'transcript' | 'settings';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [
    IconComponent,
    TitlebarComponent,
    ToastStackComponent,
    ProgressDockComponent,
    StudioViewComponent,
    ProposalsViewComponent,
    TranscriptViewComponent,
    SettingsViewComponent,
  ],
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App implements OnInit {
  readonly tab = signal<TabKey>('studio');
  readonly showLogs = signal(true);
  readonly selectedIdx = signal<number | null>(null);

  source = '';
  output = 'output/short_con_subs.mp4';
  rangeEnabled = false;
  rangeStart = '';
  rangeEnd = '';
  mode: 'auto' | 'manual' = 'auto';
  manualStart = '';
  manualEnd = '';

  readonly sectionTitle = computed(() => {
    const map: Record<TabKey, string> = {
      studio: 'Estúdio',
      proposals: 'Propostas',
      transcript: 'Transcrição',
      settings: 'Configurações',
    };
    return map[this.tab()];
  });

  readonly selectedCount = computed(
    () => this.bridge.proposals().filter((c) => c.selected).length
  );

  readonly activeProposal = computed(() => {
    const idx = this.selectedIdx();
    const list = this.bridge.proposals();
    return idx !== null && idx >= 0 && idx < list.length ? list[idx] : null;
  });

  private outputInitialized = false;

  constructor(public bridge: BridgeService) {
    effect(() => {
      const def = this.bridge.defaultOutput();
      if (!this.outputInitialized && def && def !== 'output/short_con_subs.mp4') {
        this.output = def;
        this.outputInitialized = true;
      }
    });

    effect(() => {
      if (this.bridge.proposals().length > 0 && this.selectedIdx() === null) {
        this.selectedIdx.set(0);
      }
    });
  }

  ngOnInit(): void {
    this.bridge.init();
  }

  async browseVideo(): Promise<void> {
    const p = await this.bridge.pickVideo();
    if (p) this.source = p;
  }

  async browseOutput(): Promise<void> {
    const p = await this.bridge.pickSave(this.output);
    if (p) {
      this.output = p;
      this.outputInitialized = true;
    }
  }

  async browseFont(): Promise<void> {
    const p = await this.bridge.pickFont();
    if (p) {
      this.bridge.settings.update((s) => ({ ...s, subtitles: { ...s.subtitles, font: p } }));
    }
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
    this.selectedIdx.set(null);
    await this.bridge.analyze(this.source.trim(), this.output.trim(), manual, range);
  }

  async runRender(): Promise<void> {
    const selected = this.bridge.proposals().filter((c) => c.selected);
    if (selected.length === 0) {
      this.bridge.pushToast('err', 'Marque pelo menos um trecho na aba Propostas.');
      this.tab.set('proposals');
      return;
    }
    await this.bridge.render(selected, this.output.trim());
  }

  useSegmentAsManual(seg: TranscriptSegment): void {
    this.mode = 'manual';
    this.manualStart = formatTime(seg.start);
    this.manualEnd = formatTime(seg.start + 45);
    this.bridge.pushToast('info', `Início definido em ${this.manualStart}`);
    this.tab.set('studio');
  }

  openOutputDir(): void {
    this.bridge.openFolder(this.output);
  }

  openTranscriptDir(): void {
    this.bridge.openFolder(this.bridge.transcriptFile() || this.output);
  }
}
