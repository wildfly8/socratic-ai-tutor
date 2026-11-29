import fc from 'fast-check';

// Property tests run 200 cases by default; `FC_NUM_RUNS=2000 npm test` is the deep profile.
fc.configureGlobal({ numRuns: Number(process.env['FC_NUM_RUNS'] ?? 200) });
