import { DestroyRef, signal } from '@angular/core';
import { BridgeService } from '../core/services/bridge.service';
import { VoiceOption, shouldUseVoiceInput, voiceSampleUrl } from '../core/utils/voices';

export interface VoiceTestStatus {
  ok: boolean;
  message: string;
}

/** Manages voice list loading (ignoring stale responses) and sample playback. */
export class VoiceControl {
  readonly voices = signal<VoiceOption[]>([]);
  readonly loading = signal(false);
  readonly error = signal('');
  readonly loaded = signal(false);
  readonly testing = signal(false);
  readonly testResult = signal<VoiceTestStatus | null>(null);

  private requestId = 0;
  private testId = 0;
  private sample: HTMLAudioElement | null = null;
  private destroyed = false;

  constructor(
    private bridge: BridgeService,
    destroyRef: DestroyRef
  ) {
    destroyRef.onDestroy(() => {
      this.destroyed = true;
      this.requestId++;
      this.stopSample();
    });
  }

  useTextInput(): boolean {
    return shouldUseVoiceInput(this.loading(), this.loaded(), this.error(), this.voices());
  }

  cancelLoad(): void {
    this.requestId++;
    this.loading.set(false);
    this.error.set('');
  }

  /** Forget the last result, and the one still on its way. */
  clearTest(): void {
    this.testId++;
    this.testResult.set(null);
    this.stopSample();
  }

  stopSample(): void {
    if (!this.sample) return;
    this.sample.pause();
    this.sample.src = '';
    this.sample = null;
  }

  async load(language: string, engine: string): Promise<void> {
    const req = ++this.requestId;
    this.loading.set(true);
    this.error.set('');
    try {
      const list = await this.bridge.listVoices(language, engine);
      if (this.destroyed || req !== this.requestId) return;
      this.voices.set(Array.isArray(list) ? list : []);
      this.loaded.set(true);
    } catch (err) {
      if (this.destroyed || req !== this.requestId) return;
      this.voices.set([]);
      this.loaded.set(true);
      this.error.set((err as Error).message);
    } finally {
      if (!this.destroyed && req === this.requestId) this.loading.set(false);
    }
  }

  async test(language: string, engine: string, voice: string, beforePlay?: () => void): Promise<void> {
    if (this.testing()) return;
    this.clearTest();
    const id = this.testId;
    const stale = (): boolean => this.destroyed || id !== this.testId;
    beforePlay?.();
    this.testing.set(true);
    try {
      const res = await this.bridge.testVoice(language, engine, voice);
      if (stale()) return;
      if (!res.ok) {
        this.testResult.set({ ok: false, message: res.message || 'Não foi possível gerar a amostra.' });
        return;
      }
      if (!res.file) {
        this.testResult.set({ ok: false, message: 'Nenhuma amostra foi retornada.' });
        return;
      }
      const base = await this.bridge.ensureMediaBaseUrl();
      if (stale()) return;
      const audio = new Audio(voiceSampleUrl(base, res.file));
      this.sample = audio;
      beforePlay?.();
      await audio.play();
      if (stale()) return;
      this.testResult.set({ ok: true, message: res.message || 'Amostra reproduzida.' });
    } catch (err) {
      if (!stale()) this.testResult.set({ ok: false, message: (err as Error).message });
    } finally {
      if (!this.destroyed) this.testing.set(false);
    }
  }
}
