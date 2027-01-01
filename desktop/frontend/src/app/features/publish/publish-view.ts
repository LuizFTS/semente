import { NgTemplateOutlet } from '@angular/common';
import { Component, OnDestroy, computed, inject, signal } from '@angular/core';
import { BridgeService } from '../../core/services/bridge.service';
import { PublishService } from '../../core/services/publish.service';
import {
  DESCRIPTION_LIMIT,
  PublishPost,
  TITLE_LIMIT,
  clashes,
  distribute,
  localDay,
  parseTimes,
  problems,
  showWhen,
} from '../../core/utils/publish';
import { joinTags, parseTags, tagsNote } from '../../core/utils/tags';
import { IconComponent } from '../../shared/components/icon';
import { ToggleComponent } from '../../shared/components/toggle';

const CONSOLE = 'https://console.cloud.google.com';

@Component({
  selector: 'app-publish-view',
  standalone: true,
  imports: [NgTemplateOutlet, IconComponent, ToggleComponent],
  template: `
    <div class="view-enter">
      <div class="page-head">
        <div>
          <h1 class="page-title">Publicar</h1>
          <p class="page-subtitle">Cada corte renderizado aparece aqui. Defina as datas e envie todos de uma vez, já programados.</p>
        </div>
        <button class="btn" title="Traz os vídeos que já estavam na pasta de saída" (click)="scan()">
          <app-icon name="search" [size]="14" />
          Buscar já renderizados
        </button>
      </div>

      @if (!state().channels.length) {
        <ng-container [ngTemplateOutlet]="accounts" />
      }

      @if (publish.queue().length) {
        <section class="panel">
          <div class="panel-head">
            <h2 class="panel-title">Envio</h2>
            @if (state().paused) {
              <button class="btn btn-cta btn-sm" (click)="publish.run('publish_resume')">Retomar</button>
            } @else {
              <button class="btn btn-sm" (click)="publish.run('publish_pause')">Parar</button>
            }
          </div>
          <span class="field-hint" [class.pub-bad]="state().paused" role="status">
            {{ state().paused || 'Mantenha o computador ligado até terminar. Na hora da publicação ele pode estar desligado.' }}
          </span>
          @for (p of publish.queue(); track p.id) {
            <div class="queue-row">
              <div class="queue-main">
                <span class="project-title">{{ p.title }}</span>
                <span class="field-hint tabular">
                  {{ when(p) }}
                  @if (p.state === 'sending') {
                    · {{ p.message || p.percent.toFixed(0) + '%' }}
                  } @else {
                    · Na fila
                  }
                </span>
                @if (p.state === 'sending') {
                  <div class="dock-track"><div class="dock-fill" [style.width.%]="p.percent"></div></div>
                }
              </div>
              @if (p.state === 'waiting') {
                <button
                  class="btn btn-ghost btn-sm"
                  title="Tirar da fila para editar"
                  [attr.aria-label]="'Tirar da fila: ' + p.title"
                  (click)="publish.run('publish_unqueue', { ids: [p.id] })">
                  <app-icon name="x" [size]="13" />
                </button>
              }
            </div>
          }
        </section>
      }

      @if (!publish.pending().length && !publish.queue().length) {
        <div class="empty-state">
          <div class="empty-icon-wrap"><app-icon name="send" [size]="20" /></div>
          <div style="color: var(--text); font-weight: 500">Nenhum vídeo para publicar</div>
          <div class="field-hint">Renderize um corte em Edição ou busque os que já estão na pasta de saída.</div>
        </div>
      }

      @if (publish.pending().length) {
        <section class="panel">
          <div class="panel-head">
            <h2 class="panel-title">Para publicar</h2>
            <div class="action-buttons">
              <button class="btn btn-sm" (click)="publish.select(ids(publish.pending()), true)">Marcar todos</button>
              <button class="btn btn-sm" [disabled]="!chosen().length" (click)="publish.select(ids(publish.pending()), false)">Limpar</button>
            </div>
          </div>

          @if (chosen().length) {
            <div class="pub-bulk">
              <div class="pub-rule">
                <div class="field">
                  <label class="field-label" for="pub-start">A partir de</label>
                  <input id="pub-start" type="date" [min]="today()" [value]="start()" (change)="start.set(text($event))" />
                </div>
                <div class="field">
                  <span class="field-label">Dias</span>
                  <div class="pub-days">
                    @for (d of days; track d.id) {
                      <button
                        class="pub-day"
                        [class.active]="weekdays().has(d.id)"
                        [attr.aria-pressed]="weekdays().has(d.id)"
                        [attr.aria-label]="d.name"
                        [title]="d.name"
                        (click)="toggleDay(d.id)">
                        {{ d.label }}
                      </button>
                    }
                  </div>
                </div>
                <div class="field pub-times">
                  <label class="field-label" for="pub-times">Horários</label>
                  <input id="pub-times" type="text" placeholder="12h, 18h, 21:30" [value]="times()" (input)="times.set(text($event))" />
                </div>
                <button class="btn btn-accent" (click)="spread()">Distribuir {{ chosen().length }} vídeo(s)</button>
              </div>
              <div class="pub-declare">
                @if (state().channels.length > 1) {
                  <select aria-label="Canal dos marcados" (change)="setChannel($event)">
                    <option value="" selected>Canal dos marcados…</option>
                    @for (c of state().channels; track c.id) {
                      <option [value]="c.id">{{ c.title }}</option>
                    }
                  </select>
                }
                @if (undecided().length) {
                  <span class="field-hint">{{ undecided().length }} sem declaração de IA{{ dubbed() ? ', ' + dubbed() + ' com voz sintética' : '' }}:</span>
                  <button class="btn btn-sm" (click)="publish.update(ids(undecided()), { synthetic: false })">Não tem IA</button>
                  <button class="btn btn-sm" (click)="publish.update(ids(undecided()), { synthetic: true })">Tem IA</button>
                }
              </div>
            </div>
          }

          @for (p of publish.pending(); track p.id) {
            <div class="pub-row">
              <button
                class="ui-check"
                role="checkbox"
                [class.checked]="publish.selected().has(p.id)"
                [attr.aria-checked]="publish.selected().has(p.id)"
                [attr.aria-label]="'Marcar ' + p.title"
                (click)="publish.select([p.id], !publish.selected().has(p.id))">
                @if (publish.selected().has(p.id)) {
                  <app-icon name="check" [size]="11" />
                }
              </button>
              <button class="project-open" [attr.aria-expanded]="open() === p.id" (click)="open.set(open() === p.id ? '' : p.id)">
                <span class="project-title">{{ p.title || 'Sem título' }}</span>
                <span class="field-hint" [class.pub-bad]="p.message">{{ note(p) }}</span>
              </button>
              @if (p.dubbed) {
                <span class="tag">Dublado</span>
              }
              <input
                type="datetime-local"
                class="pub-when"
                [attr.aria-label]="'Data e hora de ' + p.title"
                [value]="p.when"
                (keydown.enter)="blur($event)"
                (blur)="setWhen(p, $event)" />
              <app-icon [name]="open() === p.id ? 'chevron-up' : 'chevron-down'" [size]="14" />
            </div>
            @if (open() === p.id) {
              <div class="pub-edit">
                <div class="field">
                  <label class="field-label" [attr.for]="'t-' + p.id">Título</label>
                  <input [id]="'t-' + p.id" type="text" [value]="p.title" (change)="publish.update([p.id], { title: text($event) })" />
                  <span class="field-hint tabular" [class.pub-bad]="p.title.length > titleLimit">{{ p.title.length }} de {{ titleLimit }}</span>
                </div>
                <div class="field">
                  <label class="field-label" [attr.for]="'d-' + p.id">Descrição</label>
                  <textarea [id]="'d-' + p.id" rows="4" [value]="p.description" (change)="publish.update([p.id], { description: text($event) })"></textarea>
                  @if (p.description.length > descriptionLimit) {
                    <span class="field-hint pub-bad">{{ p.description.length }} de {{ descriptionLimit }}</span>
                  }
                </div>
                <div class="field">
                  <label class="field-label" [attr.for]="'h-' + p.id">Hashtags (vão no campo de tags)</label>
                  <textarea [id]="'h-' + p.id" rows="3" class="mono" [value]="join(p.hashtags)" (change)="publish.update([p.id], { hashtags: tags(text($event)) })"></textarea>
                  <span class="field-hint tabular">{{ tagsNote(p.hashtags) }}</span>
                </div>
                <div class="grid-2">
                  @if (state().channels.length > 1) {
                    <div class="field">
                      <label class="field-label" [attr.for]="'c-' + p.id">Canal</label>
                      <select [id]="'c-' + p.id" (change)="publish.update([p.id], { channel: text($event) })">
                        <option value="" [selected]="!p.channel">Escolha…</option>
                        @for (c of state().channels; track c.id) {
                          <option [value]="c.id" [selected]="c.id === p.channel">{{ c.title }}</option>
                        }
                      </select>
                    </div>
                  }
                  <div class="field">
                    <span class="field-label">Conteúdo realista gerado ou alterado por IA</span>
                    <div class="segmented">
                      <button class="seg-btn" [class.active]="p.synthetic === false" (click)="publish.update([p.id], { synthetic: false })">Não</button>
                      <button class="seg-btn" [class.active]="p.synthetic === true" (click)="publish.update([p.id], { synthetic: true })">Sim</button>
                    </div>
                    @if (p.dubbed) {
                      <span class="field-hint">Este corte tem voz sintética. Confira a regra do YouTube antes de marcar “Não”.</span>
                    }
                  </div>
                </div>
                <app-toggle label="Contém promoção paga" [checked]="p.paid" (checkedChange)="publish.update([p.id], { paid: $event })" />
                <app-toggle label="Conteúdo para crianças" [checked]="p.kids" (checkedChange)="publish.update([p.id], { kids: $event })" />
                <div class="pub-foot">
                  <span class="field-hint" [class.pub-bad]="p.archive_error">{{ p.archive_error || (p.archive ? 'Cópia em ' + p.archive : '') }}</span>
                  <button class="btn btn-ghost btn-sm" (click)="bridge.openFolder(p.file)">
                    <app-icon name="folder" [size]="13" />
                    Mostrar arquivo
                  </button>
                  <button class="btn btn-danger btn-sm" title="O arquivo de vídeo continua no computador" (click)="publish.run('publish_remove', { ids: [p.id] })">
                    Tirar da lista
                  </button>
                </div>
              </div>
            }
          }

          <div class="pub-send">
            @if (confirming() && chosen().length && !blocked().length) {
              <div class="pub-summary" role="status">
                <strong>{{ chosen().length }} vídeo(s) em {{ channelNames() }}</strong>
                <span class="field-hint">De {{ range().first }} até {{ range().last }}. Ficam privados até a data de cada um.</span>
                <span class="field-hint">{{ declared() }}</span>
                @if (repeated()) {
                  <span class="field-hint pub-warn">{{ repeated() }} vídeo(s) no mesmo horário de outro.</span>
                }
                @if (uncertain()) {
                  <span class="field-hint pub-bad">{{ uncertain() }} vídeo(s) podem já estar no YouTube. Confira no Studio para não duplicar.</span>
                }
              </div>
              <button class="btn" (click)="confirming.set(false)">Voltar</button>
              <button class="btn btn-cta" (click)="send()">Confirmar envio</button>
            } @else {
              <span class="field-hint pub-summary">
                @if (!chosen().length) {
                  Marque os vídeos que quer enviar.
                } @else if (blocked().length) {
                  {{ blocked().length }} de {{ chosen().length }} marcado(s) ainda não podem ser enviados. O motivo está em cada um.
                }
              </span>
              <button class="btn btn-cta" [disabled]="!chosen().length || !!blocked().length" (click)="confirming.set(true)">
                <app-icon name="send" [size]="14" />
                Enviar e programar ({{ chosen().length }})
              </button>
            }
          </div>
        </section>
      }

      @if (publish.sent().length) {
        <section class="panel">
          <div class="panel-head">
            <h2 class="panel-title">Enviados</h2>
            <span class="panel-kicker tabular">{{ publish.sent().length }}</span>
          </div>
          <span class="field-hint">Para mudar a data ou apagar um vídeo já enviado, use o YouTube Studio.</span>
          @for (p of publish.sent(); track p.id) {
            <div class="queue-row">
              <div class="queue-main">
                <span class="project-title">{{ p.title }}</span>
                <span class="field-hint tabular" [class.bad]="p.message">{{ p.message || 'Programado para ' + when(p) }}</span>
              </div>
              <button class="btn btn-sm" (click)="bridge.openUrl('https://studio.youtube.com/video/' + p.video + '/edit')">Abrir no Studio</button>
              <button
                class="btn btn-ghost btn-sm"
                title="Tira só desta lista. O vídeo continua no YouTube"
                [attr.aria-label]="'Tirar da lista: ' + p.title"
                (click)="publish.run('publish_remove', { ids: [p.id] })">
                <app-icon name="x" [size]="13" />
              </button>
            </div>
          }
        </section>
      }

      @if (state().channels.length) {
        <ng-container [ngTemplateOutlet]="accounts" />
      }

      <ng-template #accounts>
        <section class="panel">
          <div class="panel-head">
            <h2 class="panel-title">Canais do YouTube</h2>
            @if (!state().connecting) {
              <button class="btn btn-sm" [class.btn-cta]="!state().channels.length" (click)="publish.connect()">
                <app-icon name="plus" [size]="13" />
                Conectar canal
              </button>
            }
          </div>
          @for (c of state().channels; track c.id) {
            <div class="queue-row">
              <div class="queue-main"><span class="project-title">{{ c.title }}</span></div>
              <button class="btn btn-ghost btn-sm" title="Use se o acesso parar de funcionar" (click)="publish.connect(c.id)">Reconectar</button>
              <button class="btn btn-ghost btn-sm" [class.btn-danger]="leaving() === c.id" (click)="disconnect(c.id)">
                {{ leaving() === c.id ? 'Desconectar mesmo?' : 'Desconectar' }}
              </button>
            </div>
          }
          @if (state().connecting) {
            <div class="pub-login" role="status">
              <span>Autorize no navegador, com a conta dona do canal. Marque todas as permissões pedidas.</span>
              @if (publish.loginUrl()) {
                <button class="btn btn-sm" title="Para abrir em outro navegador ou perfil" (click)="copyLogin()">Copiar link</button>
              }
              <button class="btn btn-ghost btn-sm" (click)="publish.run('channel_cancel')">Cancelar</button>
            </div>
          }
          @if (state().login_error) {
            <p class="field-hint pub-bad" role="alert">{{ state().login_error }}</p>
          }
          <button class="link" [attr.aria-expanded]="help()" (click)="helpOpen.set(!help())">Como obter o arquivo de acesso do Google</button>
          @if (help()) {
            <ol class="pub-steps">
              <li>No navegador, entre <strong>só com a conta Google dona do canal</strong>.</li>
              <li>
                Abra a <button class="link" (click)="bridge.openUrl(console + '/auth/overview/personal')">página do modo pessoal</button>
                e deixe criar um projeto novo.
              </li>
              <li>Em “Application type”, escolha <strong>Desktop app</strong>, aceite os termos e clique em “Continue”.</li>
              <li>Clique em <strong>Download JSON</strong> antes de fechar. A chave não aparece de novo.</li>
              <li>
                Ative a <button class="link" (click)="bridge.openUrl(console + '/apis/library/youtube.googleapis.com')">YouTube Data API v3</button>
                no mesmo projeto, em “Enable”.
              </li>
              <li>Volte aqui, clique em “Conectar canal” e escolha o arquivo baixado.</li>
            </ol>
            <p class="field-hint">Um canal de outra conta Google precisa de um arquivo próprio, criado naquela conta.</p>
          }
        </section>

        <section class="panel">
          <div class="panel-head">
            <h2 class="panel-title">Pasta do Drive</h2>
            <div class="action-buttons">
              @if (state().archive_root) {
                <button class="btn btn-ghost btn-sm" title="As cópias já feitas continuam lá" (click)="publish.run('publish_folder', { folder: '' })">Desligar</button>
              }
              <button class="btn btn-sm" (click)="publish.pickFolder()">
                <app-icon name="folder" [size]="13" />
                {{ state().archive_root ? 'Trocar' : 'Escolher pasta' }}
              </button>
            </div>
          </div>
          @if (state().archive_root) {
            <span class="mono pub-path">{{ state().archive_root }}</span>
          }
          <span class="field-hint">
            Ao definir a data, o vídeo é copiado para ano/mês/dia da publicação dentro desta pasta. Se a data mudar antes do envio, a cópia acompanha.
            @if (!state().archive_root && state().drive) {
              O Google Drive está em {{ state().drive }}.
            }
          </span>
        </section>
      </ng-template>
    </div>
  `,
})
export class PublishViewComponent implements OnDestroy {
  readonly publish = inject(PublishService);
  readonly bridge = inject(BridgeService);
  readonly state = this.publish.state;
  readonly chosen = this.publish.chosen;

  readonly console = CONSOLE;
  readonly titleLimit = TITLE_LIMIT;
  readonly descriptionLimit = DESCRIPTION_LIMIT;
  readonly join = joinTags;
  readonly tags = parseTags;
  readonly tagsNote = tagsNote;
  readonly days = [
    { id: 1, label: 'S', name: 'Segunda' },
    { id: 2, label: 'T', name: 'Terça' },
    { id: 3, label: 'Q', name: 'Quarta' },
    { id: 4, label: 'Q', name: 'Quinta' },
    { id: 5, label: 'S', name: 'Sexta' },
    { id: 6, label: 'S', name: 'Sábado' },
    { id: 0, label: 'D', name: 'Domingo' },
  ];

  /** Dates get old while the screen is open. */
  private readonly now = signal(new Date());
  private readonly clock = setInterval(() => this.now.set(new Date()), 30_000);

  readonly today = computed(() => localDay(this.now()));
  readonly start = signal(localDay(new Date()));
  readonly weekdays = signal<ReadonlySet<number>>(new Set([0, 1, 2, 3, 4, 5, 6]));
  readonly times = signal('');
  readonly open = signal('');
  readonly confirming = signal(false);
  readonly leaving = signal('');
  readonly helpOpen = signal<boolean | null>(null);
  readonly help = computed(() => this.helpOpen() ?? !this.state().channels.length);

  readonly undecided = computed(() => this.chosen().filter((p) => p.synthetic === null));
  readonly dubbed = computed(() => this.undecided().filter((p) => p.dubbed).length);
  readonly blocked = computed(() => this.chosen().filter((p) => problems(p, this.state().channels, this.now()).length));
  readonly repeated = computed(() => this.chosen().filter((p) => clashes(p, this.state().posts)).length);
  readonly uncertain = computed(() => this.chosen().filter((p) => p.state === 'unsure').length);
  readonly range = computed(() => {
    const dates = this.chosen().map((p) => p.when).sort();
    return { first: showWhen(dates[0] ?? ''), last: showWhen(dates.at(-1) ?? '') };
  });
  readonly channelNames = computed(() => {
    const used = new Set(this.chosen().map((p) => p.channel));
    return this.state().channels.filter((c) => used.has(c.id)).map((c) => c.title).join(' e ');
  });
  readonly declared = computed(() => {
    const count = (f: (p: PublishPost) => boolean | null): string => String(this.chosen().filter(f).length || 'nenhum');
    return `Declarados com IA: ${count((p) => p.synthetic)}. Com promoção paga: ${count((p) => p.paid)}. Para crianças: ${count((p) => p.kids)}.`;
  });

  ngOnDestroy(): void {
    clearInterval(this.clock);
  }

  ids(posts: PublishPost[]): string[] {
    return posts.map((p) => p.id);
  }

  text(event: Event): string {
    return (event.target as HTMLInputElement).value.trim();
  }

  blur(event: Event): void {
    (event.target as HTMLElement).blur();
  }

  when(p: PublishPost): string {
    return showWhen(p.when);
  }

  note(p: PublishPost): string {
    if (p.message) return p.message;
    const missing = problems(p, this.state().channels, this.now());
    if (missing.length) return missing.join(' · ');
    return clashes(p, this.state().posts) ? 'Mesmo horário de outro vídeo' : 'Pronto para enviar';
  }

  /** On leaving the field: while a date is typed, each digit already makes a valid one. */
  setWhen(p: PublishPost, event: Event): void {
    const when = this.text(event).slice(0, 16);
    if (when !== p.when) void this.publish.schedule({ [p.id]: when });
  }

  toggleDay(day: number): void {
    this.weekdays.update((old) => {
      const next = new Set(old);
      if (!next.delete(day)) next.add(day);
      return next;
    });
  }

  spread(): void {
    const chosen = this.chosen();
    const moving = new Set(this.ids(chosen));
    const channels = new Set(chosen.map((p) => p.channel));
    try {
      const times = parseTimes(this.times());
      if (!times.length) throw new Error('Escreva pelo menos um horário, como 12h, 18h.');
      if (!this.weekdays().size) throw new Error('Escolha pelo menos um dia da semana.');
      const taken = new Set(this.state().posts.filter((p) => !moving.has(p.id) && channels.has(p.channel)).map((p) => p.when));
      const slots = distribute({
        start: this.start(), weekdays: this.weekdays(), times, count: chosen.length, taken, now: new Date(),
      });
      if (slots.length < chosen.length) throw new Error('Confira a data de início: não há horários suficientes.');
      void this.publish.schedule(Object.fromEntries(chosen.map((p, i) => [p.id, slots[i]])));
    } catch (err) {
      this.bridge.pushToast('err', (err as Error).message);
    }
  }

  setChannel(event: Event): void {
    const select = event.target as HTMLSelectElement;
    if (select.value) void this.publish.update(this.ids(this.chosen()), { channel: select.value });
    select.value = '';
  }

  async send(): Promise<void> {
    const ids = this.ids(this.chosen());
    this.confirming.set(false);
    if (await this.publish.run('publish_send', { ids })) this.publish.select(ids, false);
  }

  async scan(): Promise<void> {
    const r = await this.publish.run<{ found: number }>('publish_scan', { folder: this.bridge.outputDir() });
    if (r) this.bridge.pushToast('ok', r.found ? `${r.found} vídeo(s) adicionados.` : 'Nenhum vídeo novo na pasta de saída.');
  }

  disconnect(id: string): void {
    if (this.leaving() !== id) {
      this.leaving.set(id);
      return;
    }
    this.leaving.set('');
    void this.publish.run('channel_remove', { channel: id });
  }

  copyLogin(): void {
    navigator.clipboard.writeText(this.publish.loginUrl()).then(
      () => this.bridge.pushToast('ok', 'Link copiado.'),
      () => this.bridge.pushToast('err', 'Não foi possível copiar o link.')
    );
  }
}
