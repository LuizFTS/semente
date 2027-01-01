import { Injectable, computed, effect, signal, untracked } from '@angular/core';
import {
  CaptionBlock,
  CaptionFit,
  CaptionWord,
  Cut,
  EditPlan,
  Framing,
  PlanWarning,
  Sentence,
  Translation,
} from '../../core/models/plan.models';
import { ClipItem, SubtitleStyle, VideoGrade, newId, toClipItem } from '../../core/models/studio.models';
import { BridgeService } from '../../core/services/bridge.service';
import {
  blockStart,
  captionsOutdated,
  clipEnd,
  clipStart,
  copyTranslation,
  cutsDuration,
  editSentence,
  emptyTranslation,
  framePosition,
  joinSentence,
  keepFinished,
  keepManual,
  latestTexts,
  mergeTranslation,
  moveSentence,
  outgrewFraming,
  patchTranslation,
  removeRange,
  sentenceWords,
  snap,
  splitSentence,
  trimEnd,
  trimStart,
} from './plan-ops';

export interface DubInfo {
  clip_id: string;
  sentences: Sentence[];
  states: Record<string, { state: 'pending' | 'outdated' | 'ready'; speed: number; flag: string }>;
  file: string;
}

export interface AssScript {
  ass: string;
  font: string;
  font_exact: boolean;
  width: number;
  height: number;
}

interface History {
  past: EditPlan[];
  future: EditPlan[];
  key: string;
  at: number;
}

const HISTORY_LIMIT = 80;
/** Changes of the same kind within this time (a slider, typing) undo together. */
const MERGE_MS = 900;

/** State of the edit studio: which clip is open, its plan, history and playback position. */
@Injectable({ providedIn: 'root' })
export class EditorService {
  readonly clipId = signal<string | null>(null);
  readonly playhead = signal(0);
  readonly playing = signal(false);
  readonly selectedBlock = signal<string | null>(null);
  /** Stretch marked on the timeline, in source time. */
  readonly selection = signal<{ start: number; end: number } | null>(null);
  readonly dragging = signal(false);
  /** Seconds played before a new join. Shorter when the timeline is zoomed in, to keep it in sight. */
  preroll = 1.2;
  readonly seekRequest = signal<{ t: number; play: boolean } | null>(null);
  readonly planning = signal<ReadonlySet<string>>(new Set());
  readonly failed = signal<Record<string, string>>({});
  readonly script = signal<AssScript | null>(null);
  readonly dub = signal<DubInfo | null>(null);
  readonly working = signal('');

  readonly clip = computed<ClipItem | null>(
    () => this.bridge.proposals().find((c) => c.id === this.clipId()) ?? null
  );
  readonly plan = computed<EditPlan | null>(() => this.bridge.plans()[this.clipId() ?? ''] ?? null);
  readonly style = computed<SubtitleStyle>(() => this.plan()?.style ?? this.bridge.settings().subtitles);
  readonly grade = computed<VideoGrade>(() => this.plan()?.grade ?? this.bridge.settings().grade);
  readonly dynamicZoom = computed(() => this.plan()?.framing.dynamic_zoom ?? this.bridge.settings().dynamic_zoom);
  readonly duration = computed(() => cutsDuration(this.plan()?.cuts ?? []));
  /** Word edges the trim handles stick to. */
  readonly snapPoints = computed(() =>
    (this.plan()?.captions ?? []).flatMap((b) => b.words.flatMap((w) => [w.t0, w.t1]))
  );
  readonly canUndo = computed(() => this.historyVersion() >= 0 && !!this.history.get(this.clipId() ?? '')?.past.length);
  readonly canRedo = computed(
    () => this.historyVersion() >= 0 && !!this.history.get(this.clipId() ?? '')?.future.length
  );

  private readonly history = new Map<string, History>();
  private readonly historyVersion = signal(0);
  private readonly pending = new Map<string, Promise<void>>();
  private scriptKey = '';
  private scriptTimer?: ReturnType<typeof setTimeout>;
  private dubKey = '';
  private dubTimer?: ReturnType<typeof setTimeout>;
  private readonly queuedTranslate = new Set<string>();
  private wasBusy = false;
  private regrouping = false;
  /** Last regroup asked for, so an unexpected answer never becomes a loop. */
  private regroupKey = '';
  private gesture = 0;

  constructor(private bridge: BridgeService) {
    this.bridge.onTranslated = (clipId, translation) => this.handleTranslated(clipId, translation);

    // A new project replaces everything that was open.
    effect(() => {
      this.bridge.projectOpened();
      untracked(() => {
        this.history.clear();
        this.pending.clear();
        this.failed.set({});
        this.planning.set(new Set());
        this.scriptKey = '';
        this.script.set(null);
        clearTimeout(this.dubTimer);
        this.dubKey = '';
        this.dub.set(null);
        this.queuedTranslate.clear();
        const first = this.bridge.proposals()[0];
        this.clipId.set(null);
        if (first) this.open(first.id);
      });
    });

    // Captions script for the preview, produced by the same code that renders the video.
    effect(() => {
      const plan = this.plan();
      const style = this.style();
      const { width, height } = this.bridge.settings();
      if (!plan) return;
      const key = JSON.stringify([
        plan.clip_id,
        plan.cuts,
        plan.captions,
        plan.captions_on,
        plan.translation ?? null,
        style,
        width,
        height,
      ]);
      if (key === this.scriptKey) return;
      this.scriptKey = key;
      clearTimeout(this.scriptTimer);
      this.scriptTimer = setTimeout(() => void this.loadScript(key), 50);
    });

    // Sentence states and mixed preview dub track from the engine.
    effect(() => {
      const clipId = this.clipId();
      const plan = this.plan();
      const dragging = this.dragging();
      const t = plan?.translation;
      if (!clipId || !plan || !t || (!t.captions && !t.audio)) {
        clearTimeout(this.dubTimer);
        this.dubKey = '';
        this.dub.set(null);
        return;
      }
      if (dragging) return;
      const key = JSON.stringify([clipId, plan.cuts, plan.captions, t]);
      if (key === this.dubKey) return;
      if (this.dub()?.clip_id !== clipId) this.dub.set(null);
      this.dubKey = key;
      clearTimeout(this.dubTimer);
      this.dubTimer = setTimeout(() => void this.loadDub(clipId, key), 150);
    });

    // Flush sentence edits queued while another job was running.
    effect(() => {
      const busy = this.bridge.busy();
      untracked(() => {
        if (this.wasBusy && !busy && this.queuedTranslate.size > 0) {
          const ids = [...this.queuedTranslate];
          this.queuedTranslate.clear();
          void this.translate(ids);
        }
        this.wasBusy = busy;
      });
    });

    // Words per caption, size and font are style options, but they change how the captions are grouped.
    effect(() => {
      const plan = this.plan();
      const style = this.style();
      const { width, height } = this.bridge.settings();
      if (!plan || this.regrouping || !captionsOutdated(plan, style, { width, height })) return;
      const { max_words, size, font, uppercase } = style;
      const key = JSON.stringify([plan.clip_id, plan.captions_fit, plan.captions_max_words, max_words, size, font, uppercase, width, height]);
      if (key === this.regroupKey) return;
      this.regroupKey = key;
      void this.regroup(plan, max_words);
    });
  }

  // --- Opening clips --------------------------------------------------------------------------

  open(id: string): void {
    if (this.clipId() === id && (this.plan() || this.pending.has(id))) return;
    if (this.dub()?.clip_id !== id) {
      clearTimeout(this.dubTimer);
      this.dubKey = '';
      this.dub.set(null);
    }
    this.clipId.set(id);
    this.selectedBlock.set(null);
    this.selection.set(null);
    this.playing.set(false);
    void this.ensurePlan(id).then(() => {
      if (this.clipId() !== id) return;
      const plan = this.plan();
      if (plan) this.seek(clipStart(plan.cuts));
      void this.prepareOthers();
    });
  }

  /** Get the plan of a clip, analyzing the video if it doesn't have one yet. */
  ensurePlan(id: string): Promise<void> {
    const running = this.pending.get(id);
    if (running) return running;
    const clip = this.bridge.proposals().find((c) => c.id === id);
    if (!clip || this.bridge.plans()[id]) return Promise.resolve();
    const project = this.bridge.projectId();
    this.planning.update((s) => new Set(s).add(id));
    this.failed.update(({ [id]: _old, ...rest }) => rest);
    const job = this.bridge
      .invoke<{ plan: EditPlan }>('plan_clip', { clip, settings: this.bridge.settings() })
      .then(({ plan }) => {
        if (this.bridge.projectId() !== project) return;
        this.bridge.setPlan(id, plan);
        this.syncClip(id, plan);
      })
      .catch((err: Error) => this.failed.update((f) => ({ ...f, [id]: err.message })))
      .finally(() => {
        if (this.pending.get(id) === job) this.pending.delete(id);
        this.planning.update((s) => new Set([...s].filter((x) => x !== id)));
      });
    this.pending.set(id, job);
    return job;
  }

  /** Analyze the remaining clips in the background, so opening them is instant. */
  private async prepareOthers(): Promise<void> {
    const project = this.bridge.projectId();
    for (const clip of this.bridge.proposals()) {
      if (this.bridge.projectId() !== project) return;
      if (clip.selected && !this.failed()[clip.id]) await this.ensurePlan(clip.id);
    }
  }

  // --- Clip list ------------------------------------------------------------------------------

  addClip(start: number, end: number, title: string): string {
    const clip = toClipItem({ start, end, title, exact: true, edited: true });
    this.bridge.updateClips((list) => [...list, clip]);
    this.open(clip.id);
    return clip.id;
  }

  updateClip(id: string, patch: Partial<ClipItem>): void {
    this.bridge.updateClips((list) => list.map((c) => (c.id === id ? { ...c, ...patch } : c)));
  }

  removeClip(id: string): void {
    const list = this.bridge.proposals();
    const index = list.findIndex((c) => c.id === id);
    this.bridge.updateClips((l) => l.filter((c) => c.id !== id));
    this.bridge.dropPlan(id);
    this.history.delete(id);
    const next = this.bridge.proposals()[Math.min(index, list.length - 2)];
    if (next) this.open(next.id);
    else this.clipId.set(null);
  }

  /** Times typed by hand. Keeps the edits already made when the new times still fit them. */
  retime(id: string, start: number, end: number): void {
    this.updateClip(id, { start, end, exact: true, edited: true });
    const plan = this.bridge.plans()[id];
    if (!plan) return;
    if (start < clipEnd(plan.cuts) - 1 && end > clipStart(plan.cuts) + 1) {
      const cuts = trimEnd(trimStart(plan.cuts, start), end, this.bridge.videoDuration());
      this.remember(id, plan, '', false);
      this.commit(id, { ...plan, cuts, edited: true });
      if (id === this.clipId()) void this.extendFraming();
    } else {
      this.bridge.dropPlan(id);
      this.history.delete(id);
      void this.ensurePlan(id);
    }
  }

  // --- Changes and history --------------------------------------------------------------------

  /** Everything changed until `endDrag` is a single undo step. */
  startDrag(): void {
    this.gesture++;
    this.dragging.set(true);
  }

  endDrag(): void {
    this.dragging.set(false);
    void this.extendFraming();
  }

  /** Apply a change to the open plan. Changes sharing a `key` in quick succession undo together. */
  change(patch: Partial<EditPlan> | ((p: EditPlan) => Partial<EditPlan>), key = ''): void {
    const plan = this.plan();
    const id = this.clipId();
    if (!plan || !id) return;
    const next = { ...plan, ...(typeof patch === 'function' ? patch(plan) : patch), edited: true };
    const drag = this.dragging();
    this.remember(id, plan, drag ? `drag-${this.gesture}` : key, drag);
    this.commit(id, next);
  }

  private remember(id: string, plan: EditPlan, key: string, drag: boolean): void {
    const h = this.history.get(id) ?? { past: [], future: [], key: '', at: 0 };
    const now = performance.now();
    const merges = key !== '' && key === h.key && (drag || now - h.at < MERGE_MS) && h.past.length > 0;
    this.history.set(id, {
      past: merges ? h.past : [...h.past, plan].slice(-HISTORY_LIMIT),
      future: [],
      key,
      at: now,
    });
    this.historyVersion.update((v) => v + 1);
  }

  undo(): void {
    this.travel('past', 'future');
  }

  redo(): void {
    this.travel('future', 'past');
  }

  private travel(from: 'past' | 'future', to: 'past' | 'future'): void {
    const id = this.clipId();
    const plan = this.plan();
    const h = id ? this.history.get(id) : undefined;
    if (!id || !plan || !h?.[from].length) return;
    const target = h[from][h[from].length - 1];
    this.history.set(id, { ...h, [from]: h[from].slice(0, -1), [to]: [...h[to], plan], key: '', at: 0 });
    this.historyVersion.update((v) => v + 1);
    const translation =
      target.translation && plan.translation
        ? keepFinished(target.translation, plan.translation)
        : target.translation;
    this.commit(id, { ...target, translation });
  }

  private commit(id: string, plan: EditPlan): void {
    this.bridge.setPlan(id, plan);
    this.syncClip(id, plan);
  }

  /** The clip list shows the real edges of the plan. */
  private syncClip(id: string, plan: EditPlan): void {
    const start = clipStart(plan.cuts);
    const end = clipEnd(plan.cuts);
    const clip = this.bridge.proposals().find((c) => c.id === id);
    if (clip && (clip.start !== start || clip.end !== end)) {
      this.bridge.updateClips((list) => list.map((c) => (c.id === id ? { ...c, start, end } : c)));
    }
  }

  // --- Playback -------------------------------------------------------------------------------

  seek(t: number, play = false): void {
    this.playhead.set(t);
    this.seekRequest.set({ t, play });
  }

  // --- Edges and cuts -------------------------------------------------------------------------

  trim(edge: 'start' | 'end', t: number, free = false, reach = 0.12): void {
    const plan = this.plan();
    if (!plan) return;
    const target = free ? t : snap(t, this.snapPoints(), reach);
    const cuts =
      edge === 'start'
        ? trimStart(plan.cuts, target)
        : trimEnd(plan.cuts, target, this.bridge.videoDuration());
    this.change({ cuts }, `trim-${edge}`);
    this.seek(edge === 'start' ? clipStart(cuts) : Math.max(clipStart(cuts), clipEnd(cuts) - 0.05));
  }

  removePart(start: number, end: number): void {
    const plan = this.plan();
    if (!plan) return;
    const cuts = removeRange(plan.cuts, start, end);
    if (cuts === plan.cuts) {
      this.bridge.pushToast('err', 'Não dá para remover o corte inteiro.');
      return;
    }
    this.change({ cuts });
    this.selection.set(null);
    this.seek(Math.max(clipStart(cuts), start - this.preroll));
  }

  async removePauses(): Promise<void> {
    await this.request<{ cuts: Cut[]; removed: number }>('plan_pauses', 'Procurando pausas...', {}, (r) => {
      if (!r.removed) {
        this.bridge.pushToast('info', 'Este corte não tem pausas desse tamanho.');
        return;
      }
      const saved = this.duration() - cutsDuration(r.cuts);
      this.change({ cuts: r.cuts });
      this.bridge.pushToast('ok', `${r.removed} pausa(s) removida(s): ${saved.toFixed(1)}s a menos.`);
    });
  }

  /** Remove the pauses of every checked clip. Each clip has its own undo. */
  async removePausesFromSelected(): Promise<void> {
    const project = this.bridge.projectId();
    const ids = this.bridge.proposals().filter((c) => c.selected).map((c) => c.id);
    if (this.working() || !ids.length) return;
    let pauses = 0;
    let seconds = 0;
    let changed = 0;
    const failed: string[] = [];
    try {
      for (const [i, id] of ids.entries()) {
        this.working.set(`Removendo pausas: ${i + 1} de ${ids.length}...`);
        await this.ensurePlan(id);
        // Once more if the clip was edited while the engine was listening to it.
        for (let attempt = 0; attempt < 2; attempt++) {
          const plan = this.bridge.plans()[id];
          if (this.bridge.projectId() !== project) return;
          if (!plan) {
            failed.push(id);
            break;
          }
          const r = await this.bridge.invoke<{ cuts: Cut[]; removed: number }>('plan_pauses', {
            plan,
            settings: this.bridge.settings(),
          });
          const now = this.bridge.plans()[id];
          if (this.bridge.projectId() !== project || !now) return;
          if (now.cuts !== plan.cuts) continue;
          if (r.removed) {
            pauses += r.removed;
            seconds += cutsDuration(now.cuts) - cutsDuration(r.cuts);
            changed++;
            this.remember(id, now, '', false);
            this.commit(id, { ...now, cuts: r.cuts, edited: true });
          }
          break;
        }
      }
      if (failed.length) this.bridge.pushToast('err', `${failed.length} corte(s) não puderam ser preparados.`);
      if (changed) {
        this.bridge.pushToast('ok', `${pauses} pausa(s) removida(s) em ${changed} corte(s): ${seconds.toFixed(1)}s a menos.`);
      } else if (!failed.length) this.bridge.pushToast('info', 'Os cortes marcados não têm pausas desse tamanho.');
    } catch (err) {
      this.bridge.pushToast('err', (err as Error).message);
    } finally {
      this.working.set('');
    }
  }

  restoreEdges(): void {
    const plan = this.plan();
    if (!plan) return;
    this.change({ cuts: [{ start: plan.auto_start, end: plan.auto_end }] });
    this.seek(plan.auto_start);
  }

  // --- Captions -------------------------------------------------------------------------------

  changeBlocks(change: (blocks: CaptionBlock[]) => CaptionBlock[], key = ''): void {
    this.change((p) => ({ captions: change(p.captions), captions_edited: true }), key);
  }

  async setBlockText(block: CaptionBlock, text: string): Promise<void> {
    if (!text.trim()) {
      this.changeBlocks((list) => list.filter((b) => b.id !== block.id));
      return;
    }
    await this.request<{ words: CaptionWord[] }>('retime_block', '', { words: block.words, text }, ({ words }) =>
      this.changeBlocks((list) => list.map((b) => (b.id === block.id ? { ...b, words } : b)))
    );
  }

  async redoCaptions(): Promise<void> {
    await this.request<{ captions: CaptionBlock[]; captions_fit: CaptionFit }>('plan_captions', 'Refazendo legendas...', {}, (r) =>
      this.change({ ...r, captions_edited: false })
    );
  }

  private async regroup(plan: EditPlan, words: number): Promise<void> {
    this.regrouping = true;
    try {
      const r = await this.bridge.invoke<{ captions: CaptionBlock[]; captions_max_words: number; captions_fit: CaptionFit }>('plan_regroup', {
        plan,
        max_words: words,
        settings: this.bridge.settings(),
      });
      const current = this.bridge.plans()[plan.clip_id];
      if (current) this.bridge.setPlan(plan.clip_id, { ...current, ...r });
    } catch (err) {
      this.bridge.pushToast('err', (err as Error).message);
    } finally {
      this.regrouping = false;
      // A style changed while waiting (dragging a slider) is noticed when the plan is set again.
      const now = this.plan();
      if (now && captionsOutdated(now, this.style(), this.bridge.settings())) this.bridge.setPlan(now.clip_id, { ...now });
    }
  }

  selectBlock(block: CaptionBlock): void {
    this.selectedBlock.set(block.id);
    this.seek(blockStart(block) + 0.02);
  }

  // --- Framing and look -----------------------------------------------------------------------

  setFraming(patch: Partial<Framing>, key = ''): void {
    this.change((p) => ({ framing: { ...p.framing, ...patch } }), key);
  }

  /** One position for the whole clip, starting from what is on screen now. */
  fixFraming(): void {
    const plan = this.plan();
    if (plan) this.setFraming({ mode: 'fixed', ...framePosition(plan.framing, this.playhead()) });
  }

  async redoFraming(): Promise<void> {
    await this.request<{ framing: Framing; warnings: PlanWarning[] }>(
      'plan_framing',
      'Procurando o pregador...',
      {},
      ({ framing, warnings }) =>
        this.change((p) => ({
          framing: { ...framing, zoom: p.framing.zoom, dynamic_zoom: p.framing.dynamic_zoom },
          warnings,
        }))
    );
  }

  /** Locate the speaker in the part the clip gained, without asking and without a new undo step. */
  private async extendFraming(): Promise<void> {
    const plan = this.plan();
    if (!plan || !outgrewFraming(plan.framing, plan.cuts)) return;
    await this.request<{ framing: Framing; warnings: PlanWarning[] }>(
      'plan_framing',
      'Procurando o pregador no trecho novo...',
      {},
      ({ framing, warnings }) => {
        const now = this.plan();
        if (now) this.commit(now.clip_id, { ...now, framing: keepManual(framing, now.framing), warnings });
      }
    );
  }

  setStyle(patch: Partial<SubtitleStyle>): void {
    const own = this.plan()?.style;
    if (own) this.change({ style: { ...own, ...patch } }, `style-${Object.keys(patch)[0]}`);
    else this.bridge.setSubtitles(patch);
  }

  setGrade(patch: Partial<VideoGrade>): void {
    const own = this.plan()?.grade;
    if (own) this.change({ grade: { ...own, ...patch } }, `grade-${Object.keys(patch)[0]}`);
    else this.bridge.setGrade(patch);
  }

  // --- Translation and dubbing ----------------------------------------------------------------

  setTranslation(patch: Partial<Translation>, key = ''): void {
    this.change((p) => {
      const current = p.translation ?? emptyTranslation(this.bridge.settings().target_language);
      return { translation: patchTranslation(current, patch) };
    }, key);
  }

  setSentence(id: string, text: string): void {
    const plan = this.plan();
    const clipId = this.clipId();
    const t = plan?.translation;
    if (!plan || !clipId || !t) return;
    const dub = this.dub();
    const base = dub?.clip_id === clipId ? latestTexts(dub.sentences, t) : t.sentences;
    const next = editSentence(base, id, text);
    if (next === base) return;
    this.change({ translation: { ...t, sentences: next } });
    if (t.audio || !text.trim()) {
      if (this.bridge.busy()) this.queuedTranslate.add(clipId);
      else void this.translate([clipId]);
    }
  }

  /** Split a sentence before one of its original words. */
  splitSentence(s: Sentence, index: number): void {
    this.reshape((t, list, plan) => splitSentence(t, list, s.id, sentenceWords(plan, s), index, newId));
  }

  joinSentence(s: Sentence): void {
    this.reshape((t, list) => joinSentence(t, list, s.id, newId));
  }

  /** Sentences of the open clip, as the engine sees them once it answered. */
  sentenceList(): Sentence[] {
    const dub = this.dub();
    const t = this.plan()?.translation;
    if (!t) return [];
    return dub && dub.clip_id === this.clipId() ? latestTexts(dub.sentences, t) : t.sentences;
  }

  /** Change when a sentence is shown and spoken. `list` is how it was when the drag began. */
  moveSentence(list: Sentence[], id: string, part: 'move' | 'start' | 'end', value: number): void {
    const plan = this.plan();
    if (!plan?.translation) return;
    const translation = moveSentence(plan.translation, list, id, part, value, plan.cuts);
    this.change({ translation });
    const dub = this.dub();
    if (dub?.clip_id === this.clipId()) this.dub.set({ ...dub, sentences: translation.sentences });
  }

  selectSentence(s: Sentence): void {
    if (this.plan()?.translation?.captions) this.selectedBlock.set(s.id);
    this.seek(s.start + 0.02);
  }

  private reshape(edit: (t: Translation, list: Sentence[], plan: EditPlan) => Translation): void {
    const plan = this.plan();
    const clipId = this.clipId();
    const t = plan?.translation;
    const dub = this.dub();
    if (!plan || !clipId || !t || dub?.clip_id !== clipId) return;
    const next = edit(t, latestTexts(dub.sentences, t), plan);
    if (next === t) return;
    this.change({ translation: next });
    // The list comes from the engine, which takes a moment: show the change now.
    this.dub.set({
      ...dub,
      sentences: next.sentences,
      states: {
        ...dub.states,
        ...Object.fromEntries(
          next.sentences
            .filter((s) => !dub.states[s.id])
            .map((s) => [s.id, { state: s.text ? ('ready' as const) : ('pending' as const), speed: 1, flag: '' }])
        ),
      },
    });
    if (this.bridge.busy()) this.queuedTranslate.add(clipId);
    else if (t.audio && dub.sentences.some((s) => s.audio)) void this.translate([clipId]);
  }

  async translate(ids: string[]): Promise<void> {
    if (this.bridge.busy()) return;
    const clips = this.bridge.proposals().filter((c) => ids.includes(c.id));
    if (!clips.length) return;
    await Promise.all(clips.map((c) => this.pending.get(c.id)).filter(Boolean));
    if (this.bridge.busy()) return;
    const items = clips
      .map((clip) => ({ clip, plan: this.bridge.plans()[clip.id] ?? null }))
      .filter((item) => {
        const t = item.plan?.translation;
        return !!t && (t.captions || t.audio);
      });
    if (!items.length) return;
    await this.bridge.translate(items);
  }

  applyTranslationToSelected(): void {
    const source = this.plan()?.translation;
    const openId = this.clipId();
    if (!source || !openId) return;
    const targets = this.bridge.proposals().filter((c) => c.selected && c.id !== openId);
    if (!targets.length) {
      this.bridge.pushToast('info', 'Marque outros cortes em Propostas para usar esta tradução neles.');
      return;
    }
    const project = this.bridge.projectId();
    void (async () => {
      let count = 0;
      for (const clip of targets) {
        if (this.bridge.projectId() !== project) return;
        await this.ensurePlan(clip.id);
        if (this.bridge.projectId() !== project) return;
        const plan = this.bridge.plans()[clip.id];
        if (!plan) continue;
        const next = { ...plan, translation: copyTranslation(source, plan.translation), edited: true };
        this.remember(clip.id, plan, '', false);
        this.commit(clip.id, next);
        count++;
      }
      if (count > 0) {
        this.bridge.pushToast('ok', `Tradução aplicada a ${count} corte(s).`);
      }
    })();
  }

  private handleTranslated(clipId: string, done: Translation): void {
    const plan = this.bridge.plans()[clipId];
    if (!plan?.translation) return;
    this.bridge.setPlan(clipId, { ...plan, translation: mergeTranslation(plan.translation, done) });
  }

  // --- Rendering ------------------------------------------------------------------------------

  async render(ids: string[]): Promise<void> {
    const clips = this.bridge.proposals().filter((c) => ids.includes(c.id));
    if (!clips.length) {
      this.bridge.pushToast('err', 'Marque pelo menos um corte.');
      return;
    }
    await Promise.all(clips.map((c) => this.pending.get(c.id)).filter(Boolean));
    await this.bridge.render(clips.map((clip) => ({ clip, plan: this.bridge.plans()[clip.id] ?? null })));
  }

  /** File produced by the engine from the open plan: an exact frame or a quick proof. */
  async preview(kind: 'plan_frame' | 'plan_proof', t = 0): Promise<string> {
    let url = '';
    await this.request<{ file: string }>(
      kind,
      kind === 'plan_frame' ? 'Gerando quadro exato...' : 'Gerando prova...',
      { t },
      ({ file }) => (url = `${this.bridge.mediaBaseUrl()}/cache/${file}`)
    );
    return url;
  }

  /** Ask the engine something about the open plan, unless the user moves to another clip meanwhile. */
  private async request<T>(
    cmd: string,
    label: string,
    payload: Record<string, unknown>,
    use: (result: T) => void
  ): Promise<void> {
    const id = this.clipId();
    const plan = this.plan();
    if (!id || !plan) return;
    this.working.set(label);
    try {
      const result = await this.bridge.invoke<T>(cmd, { plan, settings: this.bridge.settings(), ...payload });
      if (this.clipId() === id) use(result);
    } catch (err) {
      this.bridge.pushToast('err', (err as Error).message);
    } finally {
      if (this.working() === label) this.working.set('');
    }
  }

  private async loadScript(key: string): Promise<void> {
    const plan = this.plan();
    if (!plan || key !== this.scriptKey) return;
    try {
      const script = await this.bridge.invoke<AssScript>('plan_ass', { plan, settings: this.bridge.settings() });
      if (key === this.scriptKey) this.script.set(script);
    } catch (err) {
      this.scriptKey = '';
      this.bridge.appendLog(`Prévia das legendas: ${(err as Error).message}`, 'warn');
    }
  }

  private async loadDub(clipId: string, key: string): Promise<void> {
    const plan = this.plan();
    if (!plan || this.clipId() !== clipId || key !== this.dubKey) return;
    try {
      const res = await this.bridge.invoke<Omit<DubInfo, 'clip_id'>>('plan_dub', {
        plan,
        settings: this.bridge.settings(),
      });
      if (key === this.dubKey && this.clipId() === clipId) {
        this.dub.set({ clip_id: clipId, ...res });
      }
    } catch (err) {
      if (key === this.dubKey) this.dubKey = '';
      this.bridge.appendLog(`Prévia da dublagem: ${(err as Error).message}`, 'warn');
    }
  }
}
