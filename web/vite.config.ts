import { defineConfig } from 'vitest/config';

// The page is served by the voice gateway (`create_app(hub, static_dir=...)`), which speaks to its own origin only; the
// development server stands in for it by forwarding the two paths that the page uses to a gateway on this machine.
const GATEWAY = 'http://127.0.0.1:8000';

export default defineConfig({
  build: { outDir: 'dist', target: 'es2022', assetsInlineLimit: 0, sourcemap: false },
  worker: { format: 'es' },
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: { '/voice': { target: GATEWAY, ws: true }, '/pictures': { target: GATEWAY } },
  },
  test: {
    include: ['tests/**/*.test.{ts,tsx}'],
    environment: 'node',
    setupFiles: ['tests/setup.ts'],
    testTimeout: 120_000, // a deep property run (FC_NUM_RUNS=3000) takes seconds a test; a hang still ends the run
  },
});
