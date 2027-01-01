import { Injectable, NgZone, computed, effect, inject, signal, untracked } from '@angular/core';
import { PublishPost, PublishState, isEditable } from '../utils/publish';
import { BridgeService } from './bridge.service';

const EMPTY: PublishState = {
  posts: [], channels: [], archive_root: '', drive: '', paused: '', connecting: false, login_error: '',
};

/** The clips to publish. The engine owns the list and sends it whole after each change. */
@Injectable({ providedIn: 'root' })
export class PublishService {
  private readonly bridge = inject(BridgeService);
  private readonly zone = inject(NgZone);

  readonly state = signal<PublishState>(EMPTY);
  readonly selected = signal<ReadonlySet<string>>(new Set());
  readonly loginUrl = signal('');
  readonly pending = computed(() => this.state().posts.filter(isEditable));
  readonly queue = computed(() =>
    this.state()
      .posts.filter((p) => p.state === 'waiting' || p.state === 'sending')
      .sort((a, b) => a.when.localeCompare(b.when))
  );
  readonly sent = computed(() =>
    this.state()
      .posts.filter((p) => p.state === 'sent')
      .sort((a, b) => b.when.localeCompare(a.when))
  );
  readonly sending = computed(() => this.queue().some((p) => p.state === 'sending'));
  readonly chosen = computed(() => this.pending().filter((p) => this.selected().has(p.id)));

  private last: Promise<unknown> = Promise.resolve();
  private loaded = false;

  constructor() {
    window.runtime?.EventsOn('bridge:publish', (raw) => {
      const data = (raw as { data?: PublishState })?.data;
      if (data) this.zone.run(() => this.receive(data));
    });
    effect(() => {
      if (this.bridge.ready() && !this.loaded) {
        this.loaded = true;
        untracked(() => void this.load());
      }
    });
  }

  private async load(): Promise<void> {
    try {
      this.state.set(await this.bridge.invoke<PublishState>('publish'));
    } catch {
      this.loaded = false; // asked again when the engine is back
    }
  }

  private receive(next: PublishState): void {
    const before = this.state();
    this.state.set(next);
    if (next.paused && next.paused !== before.paused && next.posts.some((p) => p.state === 'waiting')) {
      this.bridge.pushToast('err', `Publicação pausada: ${next.paused}`);
    }
    const active = (s: PublishState): boolean => s.posts.some((p) => p.state === 'waiting' || p.state === 'sending');
    if (active(before) && !active(next) && next.posts.some((p) => p.state === 'sent')) {
      const failed = next.posts.filter((p) => p.state === 'error' || p.state === 'unsure').length;
      this.bridge.pushToast(
        failed ? 'err' : 'ok',
        failed ? `Envio terminado. ${failed} vídeo(s) precisam de atenção em Publicar.` : 'Todos os vídeos da fila foram programados.'
      );
    }
    if (before.connecting && !next.connecting) {
      this.loginUrl.set('');
      if (next.channels.length && !next.login_error) this.bridge.pushToast('ok', 'Canal conectado.');
    }
  }

  /** One request after the other: a date being saved is never overtaken by the click that sends it. */
  async run<T = object>(cmd: string, payload: Record<string, unknown> = {}): Promise<T | null> {
    const turn = this.last.then(() => this.bridge.invoke<T>(cmd, payload));
    this.last = turn.catch(() => undefined);
    try {
      return await turn;
    } catch (err) {
      this.bridge.pushToast('err', (err as Error).message);
      return null;
    }
  }

  update(ids: string[], patch: Partial<PublishPost>): Promise<unknown> {
    return this.run('publish_update', { posts: Object.fromEntries(ids.map((id) => [id, patch])) });
  }

  schedule(dates: Record<string, string>): Promise<unknown> {
    const posts = Object.fromEntries(Object.entries(dates).map(([id, when]) => [id, { when }]));
    return this.run('publish_update', { posts });
  }

  select(ids: string[], on: boolean): void {
    this.selected.update((old) => {
      const next = new Set(old);
      ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
      return next;
    });
  }

  async connect(channel = ''): Promise<void> {
    const file = channel ? '' : ((await window.go?.main?.App?.PickClientFile()) ?? '');
    if (!channel && !file) return;
    const found = await this.run<{ url: string }>('channel_connect', { file, channel });
    if (!found) return;
    this.loginUrl.set(found.url);
    this.bridge.openUrl(found.url);
  }

  async pickFolder(): Promise<void> {
    const now = this.state().archive_root || this.state().drive;
    const folder = (await window.go?.main?.App?.PickFolder(now)) ?? '';
    if (folder) await this.run('publish_folder', { folder });
  }
}
