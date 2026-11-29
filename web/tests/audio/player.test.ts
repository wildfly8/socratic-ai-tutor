import { describe, expect, it } from 'vitest';
import { createPlayer } from '../../src/audio/player';
import { pcm16ToFloat } from '../../src/protocol/audio';
import { FakeContext } from './fakes';

const samples = (n: number, value = 1000): Int16Array => new Int16Array(n).fill(value);

function make(): { context: FakeContext; player: ReturnType<typeof createPlayer>; drained: () => number } {
  const context = new FakeContext();
  let drained = 0;
  const player = createPlayer(context as unknown as AudioContext, () => { drained += 1; });
  return { context, player, drained: () => drained };
}

describe('the single output queue of the tutor’s audio', () => {
  it('plays 16 kHz PCM16 through one buffer per chunk, to the speakers', () => {
    const { context, player } = make();
    player.enqueue(Int16Array.of(0, 16384, -32768, 32767));
    const source = context.sources[0]!;
    expect(source.buffer?.sampleRate).toBe(16_000);
    expect(source.buffer?.channels).toBe(1);
    expect([...(source.buffer?.data ?? [])]).toEqual([...pcm16ToFloat(Int16Array.of(0, 16384, -32768, 32767))]);
    expect(source.connectedTo).toEqual([context.destination]);
  });
  it('starts the first chunk a short lead after now and the next ones back to back, with no gap and no overlap', () => {
    const { context, player } = make();
    context.currentTime = 2;
    player.enqueue(samples(320)); // 20 ms
    player.enqueue(samples(160)); // 10 ms
    player.enqueue(samples(480)); // 30 ms
    const starts = context.sources.map((s) => s.starts[0]!);
    expect(starts[0]).toBeCloseTo(2.06, 9);
    expect(starts[1]).toBeCloseTo(2.06 + 0.02, 9);
    expect(starts[2]).toBeCloseTo(2.06 + 0.03, 9);
    expect(player.queuedMs()).toBeCloseTo(60 + 60, 3); // lead and 60 ms of audio
  });
  it('restarts a short lead after now when the queue has run dry, rather than in the past', () => {
    const { context, player } = make();
    player.enqueue(samples(160));
    context.currentTime = 5;
    player.enqueue(samples(160));
    expect(context.sources[1]!.starts[0]).toBeCloseTo(5.06, 9);
  });
  it('ignores an empty chunk', () => {
    const { context, player } = make();
    player.enqueue(new Int16Array(0));
    expect(context.sources.length).toBe(0);
  });
  it('says when the queue is empty: once, after the last chunk has ended and not before', () => {
    const { context, player, drained } = make();
    player.enqueue(samples(160));
    player.enqueue(samples(160));
    player.enqueue(samples(160));
    context.sources[0]!.end();
    context.sources[1]!.end();
    expect(drained()).toBe(0);
    context.sources[2]!.end();
    expect(drained()).toBe(1);
    player.enqueue(samples(160));
    context.sources[3]!.end();
    expect(drained()).toBe(2);
  });
  it('stops at once on flush: every chunk, the ones playing and the ones waiting, and says nothing', () => {
    const { context, player, drained } = make();
    for (let i = 0; i < 5; i++) player.enqueue(samples(1600));
    player.flush();
    for (const source of context.sources) {
      expect(source.stops).toBe(1);
      expect(source.disconnected).toBe(true);
      source.end(); // a browser may still report the end of a stopped source
    }
    expect(drained()).toBe(0);
    expect(player.queuedMs()).toBe(0);
  });
  it('starts afresh after a flush', () => {
    const { context, player } = make();
    context.currentTime = 1;
    player.enqueue(samples(16_000));
    player.flush();
    context.currentTime = 1.1;
    player.enqueue(samples(160));
    expect(context.sources[1]!.starts[0]).toBeCloseTo(1.16, 9);
  });
  it('survives a source that has already stopped by itself', () => {
    const { context, player } = make();
    player.enqueue(samples(160));
    player.enqueue(samples(160));
    context.sources[0]!.stopThrows = true;
    expect(() => player.flush()).not.toThrow();
    expect(context.sources[1]!.stops).toBe(1);
  });
  it('asks a suspended context to resume', () => {
    const { context, player } = make();
    context.state = 'suspended';
    player.enqueue(samples(160));
    expect(context.resumes).toBe(1);
  });
});
