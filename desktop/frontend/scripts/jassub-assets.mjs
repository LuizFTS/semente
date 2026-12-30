// Bundles the JASSUB worker (libass in WebAssembly) and copies its binaries to public/jassub.
// Runs automatically before `npm start` and `npm run build`.
import { build } from 'esbuild';
import { cp, mkdir, rm } from 'node:fs/promises';

const from = new URL('../node_modules/jassub/dist/', import.meta.url);
const to = new URL('../public/jassub/', import.meta.url);

await rm(to, { recursive: true, force: true });
await mkdir(to, { recursive: true });
await build({
  entryPoints: [new URL('worker/worker.js', from).pathname.replace(/^\/(\w:)/, '$1')],
  outfile: new URL('worker.js', to).pathname.replace(/^\/(\w:)/, '$1'),
  bundle: true,
  minify: true,
  format: 'esm',
  target: 'es2022',
  logLevel: 'warning',
});
for (const file of ['jassub-worker.js', 'jassub-worker.wasm', 'jassub-worker-modern.js', 'jassub-worker-modern.wasm']) {
  await cp(new URL(`wasm/${file}`, from), new URL(file, to));
}
await cp(new URL('../LICENSE', from), new URL('LICENSE.txt', to));
