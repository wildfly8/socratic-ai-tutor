/**
 * The browser's own environment for the gateway session, and the only module that opens a network connection: one
 * WebSocket, to the address that `gatewayUrl` derived from the page's own origin and that the session was given. Nothing
 * else in the page fetches, beacons, stores or logs (`tests/ui/hygiene.test.ts` checks every source file for it).
 */

import type { SessionEnv, SocketLike } from './session';

export function browserEnv(newConnectionId: () => string): SessionEnv {
  return {
    openSocket: (url: string): SocketLike => new WebSocket(url),
    setTimer: (fn: () => void, ms: number): (() => void) => {
      const handle = setTimeout(fn, ms);
      return () => clearTimeout(handle);
    },
    random: () => Math.random(),
    newConnectionId,
  };
}
