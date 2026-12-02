import { describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/console/api/client';
import { initialState, reduce, viewOf, type Action, type ConsoleState } from '../../../src/console/logic/state';
import { alert, view, wire } from '../support/data';

const run = (actions: Action[], from: ConsoleState = initialState(0)): ConsoleState => actions.reduce(reduce, from);
const msg = (v: unknown, at = 10): Action => ({ type: 'message', at, message: v });
const full = (over = {}) => wire(view(over));

describe('the stream', () => {
  it('starts connecting, is live when opened, and lost when it ends', () => {
    const s0 = initialState(5);
    expect(s0).toMatchObject({ stream: 'connecting', attempts: 0, signalAt: 5, viewAt: 5 });
    const s1 = reduce(s0, { type: 'opened', at: 7 });
    expect(s1).toMatchObject({ stream: 'live', attempts: 0, signalAt: 7 });
    const s2 = reduce(s1, { type: 'lost', at: 8 });
    expect(s2).toMatchObject({ stream: 'lost', attempts: 1 });
    expect(reduce(s2, { type: 'lost', at: 9 }).attempts).toBe(2);
    expect(reduce(s2, { type: 'opened', at: 9 })).toMatchObject({ stream: 'live', attempts: 0 });
  });
  it('stays lost while it tries again, and says "connecting" otherwise', () => {
    expect(reduce(initialState(0), { type: 'connecting' }).stream).toBe('connecting');
    const lost = run([{ type: 'opened', at: 1 }, { type: 'lost', at: 2 }]);
    expect(reduce(lost, { type: 'connecting' }).stream).toBe('lost');
  });
  it('notes a sign of life', () => {
    expect(reduce(initialState(0), { type: 'signal', at: 42 }).signalAt).toBe(42);
  });
  it('says so once when it is lost and once when it is back', () => {
    const lost = run([{ type: 'opened', at: 1 }, { type: 'lost', at: 2 }]);
    expect(lost.announcement).toMatchObject({ key: 'announce_stream_lost', urgency: 'polite', seq: 1 });
    const again = reduce(lost, { type: 'lost', at: 3 });
    expect(again.announcement).toBe(lost.announcement);
    const back = reduce(lost, { type: 'opened', at: 9 });
    expect(back.announcement).toMatchObject({ key: 'announce_stream_back', urgency: 'polite', seq: 2 });
    expect(back.stream).toBe('live');
  });
});

describe('the view', () => {
  it('is not there until every part has come, and then it is', () => {
    const s = run([msg({ class: wire(view()) && (full() as any).class })]);
    expect(viewOf(s)).toBeNull();
    const t = run([msg(full())]);
    expect(viewOf(t)).toEqual(view());
    expect(t).toMatchObject({ viewAt: 10, signalAt: 10, unreadable: 0 });
  });
  it('is changed by a part', () => {
    const s = run([msg(full()), msg({ alerts: [alert('a', 'handed_back')] }, 20)]);
    expect(viewOf(s)?.alerts).toHaveLength(1);
    expect(viewOf(s)?.rooms).toHaveLength(1);
    expect(s.viewAt).toBe(20);
  });
  it('keeps the last good view when a message cannot be read, and counts it', () => {
    const s = run([msg(full()), msg({ rooms: 'no' }, 30)]);
    expect(viewOf(s)).toEqual(view());
    expect(s).toMatchObject({ unreadable: 1, signalAt: 30, viewAt: 10 });
    expect(run([msg(full()), msg({}), msg(null), msg(7)]).unreadable).toBe(3);
    expect(reduce(s, msg(full(), 40)).unreadable).toBe(0);
  });
});

describe('what is new is said before what was said', () => {
  const pause = { name: 'pause' } as const;
  const done = run([{ type: 'sent', request: pause }, { type: 'done', request: pause }]);
  it('puts away the last result when the stream is lost and when it is back', () => {
    const lost = reduce(done, { type: 'lost', at: 1 });
    expect(lost.outcome).toBeNull();
    expect(reduce(lost, { type: 'lost', at: 2 }).outcome).toBeNull();
    const back = reduce({ ...lost, outcome: { kind: 'ok', key: 'done_skip' } }, { type: 'opened', at: 3 });
    expect(back.outcome).toBeNull();
    expect(reduce(done, { type: 'opened', at: 3 }).outcome).toEqual(done.outcome);
  });
  it('puts away the last result when an alert is announced, and keeps it when nothing new is', () => {
    const alerted = reduce(done, msg(full({ alerts: [alert('a', 'safety_hold')] })));
    expect(alerted.outcome).toBeNull();
    const quiet = reduce(done, msg(full()));
    expect(quiet.outcome).toEqual(done.outcome);
  });
});

describe('alerts that are told', () => {
  it('announce a safety hold at once and loudly, a hand-back politely', () => {
    const critical = run([msg(full({ alerts: [alert('a', 'safety_hold')] }))]);
    expect(critical.announcement).toMatchObject({ urgency: 'assertive', key: 'announce_safety_hold', alertId: 'a' });
    const notice = run([msg(full({ alerts: [alert('a', 'handed_back')] }))]);
    expect(notice.announcement).toMatchObject({ urgency: 'polite', key: 'announce_handed_back' });
    expect(run([msg(full({ alerts: [alert('a', 'breakout_ack_lost')] }))]).announcement).toMatchObject({ urgency: 'assertive', key: 'announce_breakout_ack_lost' });
    expect(run([msg(full({ alerts: [alert('a', 'facilitator_lost')] }))]).announcement).toMatchObject({ urgency: 'assertive', key: 'announce_facilitator_lost' });
    expect(run([msg(full({ alerts: [alert('a', 'other')] }))]).announcement).toMatchObject({ key: 'announce_other' });
  });
  it('say the most urgent of several new ones', () => {
    const s = run([msg(full({ alerts: [alert('a', 'handed_back'), alert('b', 'safety_hold')] }))]);
    expect(s.announcement).toMatchObject({ key: 'announce_safety_hold', alertId: 'b' });
  });
  it('are said once: the same alert in the next message is not announced again', () => {
    const v = full({ alerts: [alert('a', 'safety_hold')] });
    const s = run([msg(v)]);
    const t = reduce(s, msg(v, 20));
    expect(t.announcement).toBe(s.announcement);
    expect(t.seen.has('a')).toBe(true);
    const u = reduce(t, msg(full({ alerts: [alert('a', 'safety_hold'), alert('c', 'handed_back')] }), 30));
    expect(u.announcement).toMatchObject({ key: 'announce_handed_back', seq: 2 });
  });
  it('are not announced when they are already acknowledged, and are still marked as told', () => {
    const s = run([msg(full({ alerts: [alert('a', 'safety_hold', { acknowledged: true })] }))]);
    expect(s.announcement).toBeNull();
    expect(s.seen.has('a')).toBe(true);
  });
  it('count up the announcement, so that the same words said twice are read twice', () => {
    const s = run([msg(full({ alerts: [alert('a', 'safety_hold')] })), msg(full({ alerts: [alert('a', 'safety_hold'), alert('b', 'safety_hold')] }))]);
    expect(s.announcement).toMatchObject({ seq: 2, alertId: 'b' });
  });
});

describe('commands', () => {
  const pause = { name: 'pause' } as const;
  it('are in flight from the moment they are sent, and are done when accepted', () => {
    const sent = reduce(initialState(0), { type: 'sent', request: pause });
    expect(sent.pending.has('pause')).toBe(true);
    expect(sent.outcome).toBeNull();
    const done = reduce(sent, { type: 'done', request: pause });
    expect(done.pending.size).toBe(0);
    expect(done.outcome).toEqual({ kind: 'ok', key: 'done_pause' });
  });
  it('clear the last result when the next is sent', () => {
    const s = run([{ type: 'sent', request: pause }, { type: 'done', request: pause }, { type: 'sent', request: { name: 'skip' } }]);
    expect(s.outcome).toBeNull();
    expect(s.pending.has('skip')).toBe(true);
  });
  it('are refused in plain words and leave the view alone', () => {
    const s = run([msg(full()), { type: 'sent', request: pause }, { type: 'failed', request: pause, error: new ApiError(409, 'stale') }]);
    expect(s.pending.size).toBe(0);
    expect(s.outcome).toEqual({ kind: 'error', key: 'error_stale' });
    expect(viewOf(s)).toEqual(view());
    expect(reduce(s, { type: 'failed', request: pause, error: new Error('x') }).outcome?.key).toBe('error_unknown');
  });
  it('are busy by target: another room’s button is not held', () => {
    const s = reduce(initialState(0), { type: 'sent', request: { name: 'takeover', room: 'b1' } });
    expect(s.pending.has('takeover:b1')).toBe(true);
    expect(s.pending.has('takeover:main')).toBe(false);
  });
  it('mark an alert as acknowledged only when the server accepted it', () => {
    const ack = { name: 'ackAlert', room: 'main', body: { alert_id: 'a' } } as const;
    const sent = reduce(initialState(0), { type: 'sent', request: ack });
    expect(sent.acked.has('a')).toBe(false);
    const failed = reduce(sent, { type: 'failed', request: ack, error: new ApiError(0, 'network') });
    expect(failed.acked.has('a')).toBe(false);
    const done = reduce(sent, { type: 'done', request: ack });
    expect(done.acked.has('a')).toBe(true);
    expect(done.outcome?.key).toBe('done_ackAlert');
  });
  it('say nothing for the breakouts’ quiet acknowledgement', () => {
    const ack = { name: 'ack', room: 'b1' } as const;
    const s = run([{ type: 'sent', request: { name: 'skip' } }, { type: 'done', request: { name: 'skip' } }, { type: 'done', request: ack }]);
    expect(s.outcome?.key).toBe('done_skip');
  });
  it('can have their result put away', () => {
    expect(run([{ type: 'sent', request: pause }, { type: 'done', request: pause }, { type: 'clearOutcome' }]).outcome).toBeNull();
  });
});

describe('the acknowledgement of the breakouts', () => {
  it('is failing from the first failure until the next success', () => {
    const s = reduce(initialState(0), { type: 'heartbeat', ok: false });
    expect(s.heartbeatFailing).toBe(true);
    expect(reduce(s, { type: 'heartbeat', ok: false })).toBe(s);
    expect(reduce(s, { type: 'heartbeat', ok: true }).heartbeatFailing).toBe(false);
    const fine = initialState(0);
    expect(reduce(fine, { type: 'heartbeat', ok: true })).toBe(fine);
  });
});
