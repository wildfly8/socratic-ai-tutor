import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vitest/config';

// Three pages are built from this package: the child's talk screen (`index.html`, served by the voice gateway), the parent portal
// (`portal.html`, served by the portal's own server, `create_portal_app(static_dir=...)`) and the teacher console (`console.html`, served by the
// console's own server, which serves `web/dist` beside `create_console_app`: `python -m tests.e2e.console_server`). Each server serves its own page and the
// assets they share; the portal's server refuses to serve the talk screen's page, and the other way round is the gateway's to say.
const page = (name: string): string => fileURLToPath(new URL(name, import.meta.url));

// The talk screen's page is served by the voice gateway (`create_app(hub, static_dir=...)`), which speaks to its own origin only; the
// development server stands in for it by forwarding the two paths that the page uses to a gateway on this machine. The portal's page
// speaks to `/api` of its own server (`python -m tests.e2e.portal_server`), which the development server forwards the same way.
const GATEWAY = 'http://127.0.0.1:8000';
const PORTAL = 'http://127.0.0.1:8098';

export default defineConfig({
  build: {
    outDir: 'dist',
    target: 'es2022',
    assetsInlineLimit: 0,
    sourcemap: false,
    rollupOptions: { input: { index: page('index.html'), portal: page('portal.html'), console: page('console.html') } },
  },
  worker: { format: 'es' },
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: { '/voice': { target: GATEWAY, ws: true }, '/pictures': { target: GATEWAY }, '/api': { target: PORTAL } },
  },
  test: {
    include: ['tests/**/*.test.{ts,tsx}'],
    environment: 'node',
    setupFiles: ['tests/setup.ts'],
    testTimeout: 120_000, // a deep property run (FC_NUM_RUNS=3000) takes seconds a test; a hang still ends the run
  },
});
