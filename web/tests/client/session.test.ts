import fc from 'fast-check';
import { inspect } from 'node:util';
import { describe, expect, it } from 'vitest';
import { DEFAULT_BACKOFF } from '../../src/client/backoff';
import { GatewaySession, type SessionEvent, type SessionStatus } from '../../src/client/session';
import { textError } from '../../src/protocol/encode';
import { isUuid7 } from '../../src/protocol/uuid';
import { FakeEnv, type FakeSocket } from './fakes';

const URL = 'wss://tutor.example.test/voice';
const TOKEN = 'synthetic-session-token-4711';

function make(options: Partial<ConstructorParameters<typeof GatewaySession>[0]> = {}): { session: GatewaySession; env: FakeEnv; events: SessionEvent[]; statuses: () => string[] } {
  const env = new FakeEnv();
  const events: SessionEvent[] = [];
  const session = new GatewaySession({ url: URL, token: TOKEN, env, onEvent: (event) => events.push(event), ...options });
  const statuses = (): string[] => events.flatMap((event) => (event.kind === 'status' ? [event.status.name] : []));
  return { session, env, events, statuses };
}

function openAndListen(env: FakeEnv): FakeSocket {
  env.last.open();
  env.last.say({ type: 'state', state: 'listening' });
  return env.last;
}

describe('opening', () => {
  it('opens one socket at the gateway address and sends hello first, with the token and a new connection id', () => {
    const { session, env, statuses } = make();
    session.start();
    expect(env.sockets.map((s) => s.url)).toEqual([URL]);
    expect(statuses()).toEqual(['connecting']);
    expect(env.last.sent).toEqual([]); // nothing is sent before the socket is open
    env.last.open();
    expect(env.last.texts).toEqual([{ type: 'hello', session_token: TOKEN, connection_id: 'conn-1' }]);
    expect(env.last.binaryType).toBe('arraybuffer');
  });
  it('is open at the first state message, which it then passes on', () => {
    const { session, env, events } = make();
    session.start();
    env.last.open();
    env.last.say({ type: 'state', state: 'listening' });
    expect(events).toEqual([
      { kind: 'status', status: { name: 'connecting' } },
      { kind: 'status', status: { name: 'open' } },
      { kind: 'state', state: 'listening' },
    ]);
  });
  it('passes on later states, captions and the tutor’s audio, and only once open', () => {
    const { session, env, events } = make();
    session.start();
    env.last.open();
    env.last.sayAudio(Uint8Array.of(1, 2)); // before the first state: not the tutor's audio yet
    env.last.say({ type: 'caption', speaker: 'tutor', id: 'e-0', text: 'Too early.' }); // nor a caption
    expect(events.filter((e) => e.kind !== 'status')).toEqual([]);
    env.last.say({ type: 'state', state: 'listening' });
    env.last.say({ type: 'state', state: 'speaking' });
    env.last.say({ type: 'caption', speaker: 'tutor', id: 'e-1', text: 'What would count as a counterexample?' });
    env.last.sayAudio(Uint8Array.of(3, 4, 5));
    env.last.say({ type: 'caption', speaker: 'learner', id: 'u-1', text: 'A case where both premises hold.', modality: 'voice' });
    const rest = events.filter((e) => e.kind !== 'status');
    expect(rest.map((e) => e.kind)).toEqual(['state', 'state', 'caption', 'audio', 'caption']);
    const audio = rest[3];
    expect(audio?.kind === 'audio' && [...audio.bytes]).toEqual([3, 4, 5]);
    expect(rest[2]).toEqual({ kind: 'caption', caption: { type: 'caption', speaker: 'tutor', id: 'e-1', text: 'What would count as a counterexample?', modality: null } });
    expect(rest[4]).toEqual({ kind: 'caption', caption: { type: 'caption', speaker: 'learner', id: 'u-1', text: 'A case where both premises hold.', modality: 'voice' } });
  });
  it('ignores, and counts, a message of the earlier design and a caption that breaks the rules', () => {
    const { session, env, events } = make();
    session.start();
    openAndListen(env);
    env.last.say({ type: 'display', picture_asset_id: 'apple-1' });
    env.last.say({ type: 'languages_detected', languages: ['ko'] });
    env.last.say({ type: 'caption', speaker: 'learner', id: 'u-2', text: 'No modality.' });
    env.last.say({ type: 'caption', speaker: 'tutor', id: 'bad id', text: 'x' });
    expect(events.filter((e) => e.kind === 'caption')).toEqual([]);
    expect(session.stats().framesIgnored).toBe(4);
  });
  it('does nothing when started twice', () => {
    const { session, env } = make();
    session.start();
    session.start();
    expect(env.sockets.length).toBe(1);
  });
  it('gives up at once, without a socket, on a token the gateway would refuse', () => {
    for (const token of ['', 't'.repeat(2049)]) {
      const { session, env, statuses } = make({ token });
      session.start();
      expect(env.sockets).toEqual([]);
      expect(statuses()).toEqual(['gave_up']);
    }
  });
});

describe('frames it does not understand', () => {
  it('ignores them and counts them, whatever they are', () => {
    const { session, env, events } = make();
    session.start();
    openAndListen(env);
    const before = events.length;
    env.last.sayText('not json');
    env.last.sayText('{"type":"mystery"}');
    env.last.sayText('{"type":"state","state":"dancing"}');
    env.last.onmessage?.({ data: new Blob(['x']) });
    env.last.onmessage?.({ data: null });
    expect(events.length).toBe(before);
    expect(session.stats().framesIgnored).toBe(5);
    expect(session.status.name).toBe('open');
  });
});

describe('losing the connection', () => {
  it('waits, then reconnects with a new connection id and a new hello', () => {
    const { session, env, statuses } = make();
    env.randoms = [0, 0, 0];
    session.start();
    openAndListen(env).drop();
    expect(session.status).toEqual({ name: 'waiting', attempt: 1, delayMs: 250 });
    expect(env.sockets.length).toBe(1);
    env.advance(249);
    expect(env.sockets.length).toBe(1);
    env.advance(1);
    expect(env.sockets.length).toBe(2);
    env.last.open();
    expect(env.last.texts).toEqual([{ type: 'hello', session_token: TOKEN, connection_id: 'conn-2' }]);
    env.last.say({ type: 'state', state: 'listening' });
    expect(statuses()).toEqual(['connecting', 'open', 'waiting', 'connecting', 'open']);
  });
  it('counts only the failures since the last successful open: a long lesson that drops starts again at the first delay', () => {
    const { session, env } = make();
    env.randoms = [0, 0, 0, 0];
    session.start();
    openAndListen(env).drop();
    env.advance(10_000);
    openAndListen(env).drop();
    expect(session.status).toEqual({ name: 'waiting', attempt: 1, delayMs: 250 });
  });
  it('backs off while it cannot connect, then gives up after the budget, and starts afresh when asked again', () => {
    const { session, env } = make();
    env.randoms = Array.from({ length: 100 }, () => 1);
    session.start();
    const delays: number[] = [];
    for (let attempt = 1; attempt <= DEFAULT_BACKOFF.maxAttempts; attempt++) {
      env.last.drop(); // the socket never opened
      const status = session.status as Extract<SessionStatus, { name: 'waiting' }>;
      expect(status.name).toBe('waiting');
      expect(status.attempt).toBe(attempt);
      delays.push(status.delayMs);
      env.advance(status.delayMs);
    }
    expect(delays).toEqual([500, 1000, 2000, 4000, 8000, 10_000, 10_000, 10_000, 10_000, 10_000]);
    env.last.drop();
    expect(session.status).toEqual({ name: 'gave_up' });
    const opened = env.sockets.length;
    env.advance(120_000);
    expect(env.sockets.length).toBe(opened); // nothing more is tried
    expect(env.pendingTimers).toBe(0);
    session.start();
    expect(env.sockets.length).toBe(opened + 1);
    env.last.drop();
    expect((session.status as { attempt: number }).attempt).toBe(1);
  });
  it('treats a socket that cannot even be constructed as a failure', () => {
    const { session, env, statuses } = make();
    env.failOpen = 1;
    env.randoms = [0];
    session.start();
    expect(session.status.name).toBe('waiting');
    env.advance(300);
    expect(env.sockets.length).toBe(1);
    expect(statuses()).toEqual(['connecting', 'waiting', 'connecting']);
  });
  it('reconnects after a close with reason error, which the gateway sends for a bad frame, an expired token or a silent tutoring service', () => {
    const { session, env } = make();
    env.randoms = [0];
    session.start();
    env.last.open();
    env.last.say({ type: 'closed', reason: 'error' });
    expect(env.sockets[0]!.closedWith).toBe(1000);
    expect(session.status).toEqual({ name: 'waiting', attempt: 1, delayMs: 250 });
    env.advance(250);
    expect(env.sockets.length).toBe(2);
  });
  it('ignores what a socket it has left says afterwards', () => {
    const { session, env, events } = make();
    session.start();
    const first = openAndListen(env);
    first.say({ type: 'closed', reason: 'error' });
    env.advance(1000);
    const before = events.length;
    first.ghostSay({ type: 'state', state: 'speaking' });
    first.ghostSay({ type: 'closed', reason: 'fenced' });
    first.drop();
    first.onopen?.({});
    expect(events.length).toBe(before);
    expect(env.sockets.length).toBe(2);
  });
});

describe('fencing: this lesson is continuing in another window', () => {
  it('stays closed: no reconnection, however long it waits and whatever it is asked', () => {
    const { session, env, statuses } = make();
    session.start();
    const socket = openAndListen(env);
    socket.say({ type: 'closed', reason: 'fenced' });
    expect(session.status).toEqual({ name: 'fenced' });
    expect(socket.closedWith).toBe(1000);
    expect(env.pendingTimers).toBe(0);
    env.advance(10 * 60_000);
    session.start();
    session.stop();
    expect(env.sockets.length).toBe(1);
    expect(session.status).toEqual({ name: 'fenced' });
    expect(statuses()).toEqual(['connecting', 'open', 'fenced']);
  });
  it('stays closed even when the socket then drops, or the gateway says more', () => {
    const { session, env } = make();
    session.start();
    const socket = openAndListen(env);
    socket.say({ type: 'closed', reason: 'fenced' });
    socket.drop();
    socket.ghostSay({ type: 'state', state: 'listening' });
    socket.ghostSay({ type: 'closed', reason: 'error' });
    env.advance(60_000);
    expect(env.sockets.length).toBe(1);
    expect(session.status.name).toBe('fenced');
  });
  it('is fenced while connecting too: the gateway may fence before the first state', () => {
    const { session, env } = make();
    session.start();
    env.last.open();
    env.last.say({ type: 'closed', reason: 'fenced' });
    expect(session.status.name).toBe('fenced');
  });
});

describe('the lesson ended', () => {
  it('closes for good and does not reconnect', () => {
    const { session, env } = make();
    session.start();
    openAndListen(env).say({ type: 'closed', reason: 'ended' });
    expect(session.status).toEqual({ name: 'ended' });
    env.advance(60_000);
    session.start();
    expect(env.sockets.length).toBe(1);
  });
});

describe('stopping', () => {
  it('closes the socket, cancels a pending retry and ignores what comes later', () => {
    const { session, env, statuses } = make();
    session.start();
    const socket = openAndListen(env);
    session.stop();
    expect(socket.closedWith).toBe(1000);
    expect(session.status).toEqual({ name: 'stopped' });
    socket.drop();
    expect(statuses()).toEqual(['connecting', 'open', 'stopped']);
    session.start(); // a stopped session may start again, with a new connection id
    expect(env.sockets.length).toBe(2);
    env.last.open();
    expect(env.last.texts[0]!['connection_id']).toBe('conn-2');
  });
  it('cancels the retry that was waiting', () => {
    const { session, env } = make();
    session.start();
    env.last.drop();
    expect(env.pendingTimers).toBe(1);
    session.stop();
    expect(env.pendingTimers).toBe(0);
    env.advance(60_000);
    expect(env.sockets.length).toBe(1);
  });
  it('can be called from the callback that reports a status', () => {
    const env = new FakeEnv();
    let session!: GatewaySession;
    session = new GatewaySession({ url: URL, token: TOKEN, env, onEvent: (event) => { if (event.kind === 'status' && event.status.name === 'connecting') session.stop(); } });
    session.start();
    expect(env.sockets.length).toBe(0);
    expect(session.status.name).toBe('stopped');
  });
  it('survives a callback that throws', () => {
    const env = new FakeEnv();
    const session = new GatewaySession({ url: URL, token: TOKEN, env, onEvent: () => { throw new Error('the screen broke'); } });
    session.start();
    env.last.open();
    env.last.say({ type: 'state', state: 'listening' });
    expect(session.status.name).toBe('open');
    expect(session.stats().callbackErrors).toBeGreaterThan(0);
  });
});

describe('sending', () => {
  it('sends audio frames of a whole number of 10 ms, once open, and says whether it did', () => {
    const { session, env } = make();
    expect(session.sendAudio(new Uint8Array(640))).toBe(false); // not started
    session.start();
    env.last.open();
    expect(session.sendAudio(new Uint8Array(640))).toBe(false); // hello is sent but the gateway has not said listening
    env.last.say({ type: 'state', state: 'listening' });
    expect(session.sendAudio(new Uint8Array(640))).toBe(true);
    expect(session.sendAudio(new Uint8Array(32_000))).toBe(true);
    expect(env.last.binaries.map((b) => b.length)).toEqual([640, 32_000]);
  });
  it('never sends a frame the gateway would answer by closing the connection', () => {
    const { session, env } = make();
    session.start();
    openAndListen(env);
    for (const size of [0, 1, 319, 321, 639, 32_320, 64_000]) expect(session.sendAudio(new Uint8Array(size))).toBe(false);
    expect(env.last.binaries).toEqual([]);
    expect(session.stats().audioRejected).toBe(7);
  });
  it('drops audio rather than queue it when the network cannot keep up', () => {
    const { session, env } = make();
    session.start();
    openAndListen(env);
    env.last.bufferedAmount = 200_000;
    expect(session.sendAudio(new Uint8Array(640))).toBe(false);
    expect(session.stats().audioDropped).toBe(1);
    env.last.bufferedAmount = 0;
    expect(session.sendAudio(new Uint8Array(640))).toBe(true);
  });
  it('says tap to talk down and up, once open', () => {
    const { session, env } = make();
    expect(session.sendTalkButton(true)).toBe(false);
    session.start();
    openAndListen(env);
    expect(session.sendTalkButton(true)).toBe(true);
    expect(session.sendTalkButton(false)).toBe(true);
    expect(env.last.texts.slice(1)).toEqual([
      { type: 'talk_button', state: 'down' },
      { type: 'talk_button', state: 'up' },
    ]);
  });
  it('reports a socket that throws on send as not sent', () => {
    const { session, env } = make();
    session.start();
    openAndListen(env);
    env.last.send = () => { throw new Error('closing'); };
    expect(session.sendAudio(new Uint8Array(640))).toBe(false);
    expect(session.sendTalkButton(true)).toBe(false);
    expect(session.sendText('Hello.', false)).toEqual({ ok: false, reason: 'failed' });
    expect(session.sendStop()).toBe(false);
  });
  it('sends a typed message, once open, with whether any of it was pasted', () => {
    const { session, env } = make();
    expect(session.sendText('Too soon.', false)).toEqual({ ok: false, reason: 'not_open' }); // not started
    session.start();
    env.last.open();
    expect(session.sendText('Not yet.', false)).toEqual({ ok: false, reason: 'not_open' }); // hello is sent but the gateway has not answered
    env.last.say({ type: 'state', state: 'listening' });
    expect(session.sendText('I think the second premise is false.', false)).toEqual({ ok: true });
    expect(session.sendText('copied from my notes', true)).toEqual({ ok: true });
    expect(env.last.texts.slice(1)).toEqual([
      { type: 'text', text: 'I think the second premise is false.', pasted: false },
      { type: 'text', text: 'copied from my notes', pasted: true },
    ]);
  });
  it('sends nothing the gateway would answer by closing the connection, and says why', () => {
    const { session, env } = make();
    session.start();
    openAndListen(env);
    expect(session.sendText('', false)).toEqual({ ok: false, reason: 'blank_text' });
    expect(session.sendText('   \n', false)).toEqual({ ok: false, reason: 'blank_text' });
    expect(session.sendText('x'.repeat(2001), false)).toEqual({ ok: false, reason: 'text_too_long' });
    expect(session.sendText('a\ud800', false)).toEqual({ ok: false, reason: 'invalid_text' });
    expect(session.sendText('x'.repeat(2000), false)).toEqual({ ok: true });
    expect(env.last.texts.length).toBe(2); // hello and the one message that was fine
  });
  it('does not keep a typed message for a later connection: it goes now or not at all', () => {
    const { session, env } = make();
    session.start();
    openAndListen(env);
    env.last.drop();
    expect(session.sendText('Lost.', false)).toEqual({ ok: false, reason: 'not_open' });
    env.advance(DEFAULT_BACKOFF.capMs);
    openAndListen(env);
    expect(env.last.texts).toEqual([{ type: 'hello', session_token: TOKEN, connection_id: 'conn-2' }]);
  });
  it('sends Stop, once open', () => {
    const { session, env } = make();
    expect(session.sendStop()).toBe(false);
    session.start();
    expect(session.sendStop()).toBe(false); // connecting
    openAndListen(env);
    expect(session.sendStop()).toBe(true);
    expect(env.last.texts.slice(1)).toEqual([{ type: 'stop' }]);
  });
  it('never puts the learner’s words in an error or in what it counts', () => {
    const { session, env, events } = make();
    session.start();
    openAndListen(env);
    const words = 'synthetic-private-words-4711';
    session.sendText(`${words}\ud800`, false);
    session.sendText(words.repeat(100), false);
    const seen = [JSON.stringify(session.stats()), JSON.stringify(session.status), JSON.stringify(events)].join('\n');
    expect(seen).not.toContain(words);
  });
});

describe('the credential', () => {
  it('appears in the hello frame and nowhere else', () => {
    const { session, env, events } = make();
    session.start();
    openAndListen(env);
    session.sendTalkButton(true);
    session.sendAudio(new Uint8Array(640));
    env.last.say({ type: 'closed', reason: 'error' });
    const seen = [
      JSON.stringify(events), JSON.stringify(session), String(session), inspect(session, { depth: 6, showHidden: true }),
      JSON.stringify(session.stats()), JSON.stringify(session.status),
      ...env.sockets.flatMap((s) => s.sent.slice(1).map((frame) => (typeof frame === 'string' ? frame : ''))),
    ].join('\n');
    expect(seen).not.toContain(TOKEN);
    expect(env.sockets[0]!.texts[0]).toMatchObject({ session_token: TOKEN });
  });
});

describe('connection ids', () => {
  it('are a UUIDv7 by default and a new one for every connection', () => {
    const env = new FakeEnv();
    env.newConnectionId = (() => { const ids = ['0192f0a0-b1c2-7abc-8def-0123456789ab', '0192f0a0-b1c3-7abc-8def-0123456789ab']; return () => ids.shift()!; })();
    const session = new GatewaySession({ url: URL, token: TOKEN, env, onEvent: () => undefined });
    env.randoms = [0];
    session.start();
    env.last.open();
    env.last.drop();
    env.advance(1000);
    env.last.open();
    const ids = env.sockets.map((s) => s.texts[0]!['connection_id'] as string);
    expect(ids.every(isUuid7)).toBe(true);
    expect(new Set(ids).size).toBe(2);
  });
});

describe('whatever the network and the gateway do', () => {
  type Operation =
    | { op: 'start' } | { op: 'stop' } | { op: 'open' } | { op: 'drop' } | { op: 'advance'; ms: number }
    | { op: 'state'; state: 'listening' | 'thinking' | 'speaking' } | { op: 'closed'; reason: 'fenced' | 'ended' | 'error' }
    | { op: 'audio_in' } | { op: 'audio_out'; ms: number } | { op: 'talk'; down: boolean } | { op: 'garbage'; text: string }
    | { op: 'type'; text: string } | { op: 'stopbutton' } | { op: 'caption' };

  const operation: fc.Arbitrary<Operation> = fc.oneof(
    { weight: 3, arbitrary: fc.constant<Operation>({ op: 'start' }) },
    { weight: 1, arbitrary: fc.constant<Operation>({ op: 'stop' }) },
    { weight: 4, arbitrary: fc.constant<Operation>({ op: 'open' }) },
    { weight: 3, arbitrary: fc.constant<Operation>({ op: 'drop' }) },
    { weight: 4, arbitrary: fc.integer({ min: 0, max: 12_000 }).map<Operation>((ms) => ({ op: 'advance', ms })) },
    { weight: 4, arbitrary: fc.constantFrom<'listening' | 'thinking' | 'speaking'>('listening', 'thinking', 'speaking').map<Operation>((state) => ({ op: 'state', state })) },
    { weight: 3, arbitrary: fc.constantFrom<'fenced' | 'ended' | 'error'>('fenced', 'ended', 'error').map<Operation>((reason) => ({ op: 'closed', reason })) },
    { weight: 2, arbitrary: fc.constant<Operation>({ op: 'audio_in' }) },
    { weight: 3, arbitrary: fc.oneof(fc.integer({ min: 1, max: 100 }).map((tens) => tens * 10), fc.integer({ min: 0, max: 1200 })).map<Operation>((ms) => ({ op: 'audio_out', ms })) }, // whole 10 ms, or any length
    { weight: 2, arbitrary: fc.boolean().map<Operation>((down) => ({ op: 'talk', down })) },
    { weight: 1, arbitrary: fc.string({ maxLength: 30 }).map<Operation>((text) => ({ op: 'garbage', text })) },
    { weight: 2, arbitrary: fc.oneof(fc.string({ maxLength: 40 }), fc.constantFrom('', '   ', 'x'.repeat(2001), 'a\ud800b', 'Hello.')).map<Operation>((text) => ({ op: 'type', text })) },
    { weight: 1, arbitrary: fc.constant<Operation>({ op: 'stopbutton' }) },
    { weight: 2, arbitrary: fc.constant<Operation>({ op: 'caption' }) },
  );

  const seen = { open: 0, waiting: 0, fenced: 0, ended: 0, stopped: 0, audio: 0, talk: 0, reconnected: 0, typed: 0, stop: 0, caption: 0 };

  it('keeps the rules of the protocol on every run', () => {
    fc.assert(
      fc.property(fc.array(operation, { minLength: 20, maxLength: 80, size: 'max' }), fc.array(fc.double({ min: 0, max: 1, noNaN: true }), { maxLength: 12 }), (rest, randoms) => {
        const operations: Operation[] = [{ op: 'start' }, ...rest]; // most runs begin by starting, as a screen does
        const { session, env, events } = make();
        env.randoms = [...randoms];
        const heardListening = new Set<FakeSocket>(); // sockets on which the gateway has spoken since the session opened them
        let terminal: 'fenced' | 'ended' | null = null;
        let socketsAtTerminal = 0;
        for (const step of operations) {
          const socket = env.sockets[env.sockets.length - 1];
          switch (step.op) {
            case 'start': session.start(); break;
            case 'stop': session.stop(); break;
            case 'open': if (socket && socket.readyState === 0) socket.open(); break;
            case 'drop': if (socket && socket.readyState !== 3) socket.drop(); break;
            case 'advance': env.advance(step.ms); break;
            case 'state':
              if (socket && socket.live && socket.readyState === 1) heardListening.add(socket); // a socket hears nothing before it opens
              socket?.say({ type: 'state', state: step.state });
              break;
            case 'closed': socket?.say({ type: 'closed', reason: step.reason }); break;
            case 'audio_in': socket?.sayAudio(new Uint8Array(64)); break;
            case 'audio_out': {
              const sent = session.sendAudio(new Uint8Array(step.ms * 32));
              if (sent) {
                expect(heardListening.has(env.last)).toBe(true); // audio goes out only on a socket the gateway has answered
                seen.audio += 1;
              }
              break;
            }
            case 'talk': if (session.sendTalkButton(step.down)) seen.talk += 1; break;
            case 'garbage': socket?.sayText(step.text); break;
            case 'type': {
              const result = session.sendText(step.text, false);
              if (result.ok) {
                expect(heardListening.has(env.last)).toBe(true); // a typed message goes out only on a socket the gateway has answered
                seen.typed += 1;
              }
              break;
            }
            case 'stopbutton': if (session.sendStop()) seen.stop += 1; break;
            case 'caption': socket?.say({ type: 'caption', speaker: 'tutor', id: 'e-1', text: 'A question?' }); break;
          }
          const name = session.status.name;
          if (name in seen) seen[name as keyof typeof seen] += 1;
          // a fenced or ended session is closed for good: nothing is opened or scheduled after it
          if (name === 'fenced' || name === 'ended') {
            if (terminal === null) { terminal = name; socketsAtTerminal = env.sockets.length; }
            expect(name).toBe(terminal);
            expect(env.sockets.length).toBe(socketsAtTerminal);
            expect(env.pendingTimers).toBe(0);
          }
          // one socket at a time, and none while the session is not connecting or open
          const alive = env.sockets.filter((s) => s.live).length;
          expect(alive).toBe(name === 'connecting' || name === 'open' ? 1 : 0);
          // the retry counter stays inside the budget
          if (session.status.name === 'waiting') expect(session.status.attempt).toBeLessThanOrEqual(DEFAULT_BACKOFF.maxAttempts);
          // a pending retry exists exactly while the session waits
          expect(env.pendingTimers).toBe(name === 'waiting' ? 1 : 0);
        }
        // hello is the first text frame of every socket that sent anything, exactly once, and no two sockets share an id
        const ids = new Set<string>();
        for (const socket of env.sockets) {
          const texts = socket.texts;
          if (texts.length > 0) {
            expect(texts[0]!['type']).toBe('hello');
            expect(texts.filter((t) => t['type'] === 'hello').length).toBe(1);
            const id = texts[0]!['connection_id'] as string;
            expect(ids.has(id)).toBe(false);
            ids.add(id);
          }
          // every audio frame is one the gateway accepts, and none went before the hello
          if (socket.binaries.length > 0) expect(texts.length).toBeGreaterThan(0);
          for (const frame of socket.binaries) expect(frame.length % 320 === 0 && frame.length > 0 && frame.length <= 32_000).toBe(true);
          // every typed message is one the gateway accepts: some words, within the bound, that can be written as UTF-8
          for (const text of texts.filter((t) => t['type'] === 'text')) {
            expect(typeof text['text'] === 'string' && textError(text['text']) === null).toBe(true);
            expect(typeof text['pasted']).toBe('boolean');
          }
        }
        for (const event of events) expect(['status', 'state', 'caption', 'audio']).toContain(event.kind);
        seen.caption += events.filter((event) => event.kind === 'caption').length;
        if (env.sockets.length > 1) seen.reconnected += 1;
      }),
      { numRuns: 300 },
    );
    // the property was not vacuous: every situation it speaks about was reached
    for (const [situation, count] of Object.entries(seen)) expect([situation, count > 0]).toEqual([situation, true]);
  });

  it('gives up after the budget, and only then, in a storm of failures, and keeps every rule on the way', () => {
    const storm = fc.array(fc.constantFrom('drop', 'advance', 'closed-error', 'open'), { minLength: 30, maxLength: 70 });
    let gaveUp = 0;
    fc.assert(
      fc.property(storm, fc.array(fc.double({ min: 0, max: 1, noNaN: true }), { maxLength: 12 }), (steps, randoms) => {
        const { session, env } = make();
        env.randoms = [...randoms];
        session.start();
        let failures = 0;
        for (const step of steps) {
          const socket = env.last;
          if (session.status.name === 'gave_up') break;
          if (step === 'drop' && socket.readyState !== 3) { socket.drop(); failures += 1; }
          else if (step === 'closed-error' && socket.live) { socket.open(); socket.say({ type: 'closed', reason: 'error' }); failures += 1; }
          else if (step === 'open' && socket.readyState === 0) socket.open();
          else if (step === 'advance') env.advance(11_000);
          if (session.status.name === 'waiting') expect(session.status.attempt).toBeLessThanOrEqual(DEFAULT_BACKOFF.maxAttempts);
        }
        if (session.status.name === 'gave_up') {
          gaveUp += 1;
          expect(failures).toBeGreaterThan(DEFAULT_BACKOFF.maxAttempts); // never before the eleventh failure in a row
          const opened = env.sockets.length;
          env.advance(600_000);
          expect(env.sockets.length).toBe(opened);
        }
      }),
      { numRuns: 200 },
    );
    expect(gaveUp).toBeGreaterThan(0);
  });
});
