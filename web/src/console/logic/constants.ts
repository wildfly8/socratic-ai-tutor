/** The numbers of the console. Where a number is the spec's it says which; the others are proposals that are set with the educators (FAC-Q11). */

export const ACK_EVERY_S = 10; // the console's acknowledgement of a breakout, every 10 s (teacher-console-api.md; FAC-D12, ackTimeoutS = 30)
export const FACILITATOR_LOST_AFTER_S = 15; // R: a heartbeat older than this is "Lumi is not in the room" (FAC-P4 S-P4.5; a proposal)
export const STALE_AFTER_MS = 45_000; // a stream with no byte (not even a keepalive, which the server sends every 15 s) for this long is dead
export const WATCH_EVERY_MS = 5_000; // how often the stream's liveness is checked
export const BACKOFF_FIRST_MS = 1_000;
export const BACKOFF_MAX_MS = 15_000;
export const TICK_MS = 1_000; // the on-screen clocks
export const CUE_KIND = 'reanchor'; // the one teacher's cue the screen offers: "bring the room back" (the kinds are an id of the plan's, FAC-Q11)
