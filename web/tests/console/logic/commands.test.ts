import { describe, expect, it } from 'vitest';
import { ackAlertRequest, breakoutCandidates, breakoutRequest, canCue, canEnd, canInvite, canOpenBreakout, canPause, canRelease, canRemove, canResume, canSkip, canStart, canTakeOver, cueRequest, heartbeatTargets, targetOf } from '../../../src/console/logic/commands';
import type { ClassStatus } from '../../../src/console/api/types';
import { classInfo, member, room, view } from '../support/data';

const st = (status: ClassStatus, over = {}) => view({ class: classInfo({ status, ...over }) });
const why = (a: { ok: boolean; why?: string }) => (a.ok ? 'ok' : a.why);

describe('start', () => {
  it('needs an open class and every teacher’s console', () => {
    expect(why(canStart(st('Open')))).toBe('ok');
    expect(why(canStart(st('Running')))).toBe('why_not_open');
    expect(why(canStart({ ...st('Open'), teachers: [{ id: 'T-1', console_connected: true }, { id: 'T-2', console_connected: false }] }))).toBe('why_console_missing');
    expect(why(canStart({ ...st('Open'), teachers: [] }))).toBe('why_console_missing');
  });
});
describe('pause and resume', () => {
  it('pause needs a running or closing class with a live room', () => {
    expect(why(canPause(st('Running')))).toBe('ok');
    expect(why(canPause(st('Closing')))).toBe('ok');
    expect(why(canPause(st('Open')))).toBe('why_not_running');
    expect(why(canPause(st('Ended')))).toBe('why_not_running');
    expect(why(canPause({ ...st('Running'), rooms: [room('main', { mode: 'Paused' })] }))).toBe('why_nothing_to_pause');
    expect(why(canPause({ ...st('Running'), rooms: [room('main', { mode: 'Paused' }), room('b1')] }))).toBe('ok');
  });
  it('resume needs a paused, handed-back or held room', () => {
    for (const mode of ['Paused', 'HandedBack', 'SafetyHold'] as const) expect(why(canResume({ ...st('Running'), rooms: [room('main', { mode })] })), mode).toBe('ok');
    expect(why(canResume(st('Running')))).toBe('why_nothing_to_resume');
    expect(why(canResume({ ...st('Running'), rooms: [room('main', { mode: 'TakenOver' })] }))).toBe('why_nothing_to_resume');
    expect(why(canResume({ ...st('Ended'), rooms: [room('main', { mode: 'Paused' })] }))).toBe('why_not_running');
    expect(why(canResume({ ...st('Closing'), rooms: [room('main', { mode: 'Paused' })] }))).toBe('ok');
  });
});
describe('skip, cue, end', () => {
  it('skip only while running and not at the last step', () => {
    expect(why(canSkip(st('Running')))).toBe('ok');
    expect(why(canSkip(st('Closing')))).toBe('why_not_running_skip');
    expect(why(canSkip(st('Open')))).toBe('why_not_running_skip');
    expect(why(canSkip(st('Running', { phase: { index: 3, kind: 'Close', elapsed_s: 0, budget_s: 60 } })))).toBe('why_last_phase');
    expect(why(canSkip(st('Running', { phase: null })))).toBe('ok');
  });
  it('cue only while running', () => {
    expect(why(canCue(st('Running')))).toBe('ok');
    expect(why(canCue(st('Closing')))).toBe('why_not_running');
  });
  it('end until it has ended', () => {
    expect(why(canEnd(st('Open')))).toBe('ok');
    expect(why(canEnd(st('Closing')))).toBe('ok');
    expect(why(canEnd(st('Ended')))).toBe('why_ended');
  });
});
describe('a room', () => {
  const main = room('main');
  it('is taken over unless it is already, and not before the class runs', () => {
    expect(why(canTakeOver(st('Running'), main))).toBe('ok');
    expect(why(canTakeOver(st('Running'), room('main', { mode: 'TakenOver' })))).toBe('why_already_taken');
    expect(why(canTakeOver(st('Open'), main))).toBe('why_not_running');
    expect(why(canTakeOver(st('Ended'), main))).toBe('why_not_running');
    expect(why(canTakeOver(st('Closing'), main))).toBe('ok');
  });
  it('is released only when taken over', () => {
    expect(why(canRelease(st('Running'), room('main', { mode: 'TakenOver' })))).toBe('ok');
    expect(why(canRelease(st('Running'), main))).toBe('why_not_taken');
    expect(why(canRelease(st('Ended'), room('main', { mode: 'TakenOver' })))).toBe('why_ended');
  });
  it('invites a ready child of a live room in a running class', () => {
    const ready = member('c', 'x');
    expect(why(canInvite(st('Running'), main, ready))).toBe('ok');
    expect(why(canInvite(st('Closing'), main, ready))).toBe('ok');
    expect(why(canInvite(st('Open'), main, ready))).toBe('why_not_running');
    expect(why(canInvite(st('Running'), room('main', { mode: 'Paused' }), ready))).toBe('why_room_not_live');
    for (const over of [{ present: false }, { eligible: false }, { released: true }]) expect(why(canInvite(st('Running'), main, member('c', 'x', over)))).toBe('why_child_not_invitable');
  });
  it('removes a child until the class has ended', () => {
    expect(why(canRemove(st('Running')))).toBe('ok');
    expect(why(canRemove(st('Open')))).toBe('ok');
    expect(why(canRemove(st('Ended')))).toBe('why_ended');
  });
});
describe('a breakout', () => {
  it('takes ready children of the main room', () => {
    const v = view({ rooms: [room('main', { members: [member('c1', 'a'), member('c2', 'b', { present: false }), member('c3', 'c', { eligible: false })] }), room('b1', { members: [member('c4', 'd')] })] });
    expect(breakoutCandidates(v).map((m) => m.id)).toEqual(['c1']);
    expect(breakoutCandidates(view({ rooms: [room('b1')] }))).toEqual([]);
    expect(why(canOpenBreakout(v))).toBe('ok');
    expect(why(canOpenBreakout({ ...v, rooms: [room('main', { members: [] })] }))).toBe('why_no_candidates');
    expect(why(canOpenBreakout(st('Closing')))).toBe('why_not_running');
  });
  it('is acknowledged in each open breakout, or in the main room when there is none, and only while the class runs', () => {
    expect(heartbeatTargets(view({ rooms: [room('main'), room('b1'), room('b2')] }))).toEqual(['b1', 'b2']);
    expect(heartbeatTargets(view({ rooms: [room('main')] }))).toEqual(['main']);
    expect(heartbeatTargets(view({ rooms: [] }))).toEqual([]);
    expect(heartbeatTargets(st('Closing'))).toEqual(['main']);
    expect(heartbeatTargets(st('Open'))).toEqual([]);
    expect(heartbeatTargets(st('Ended'))).toEqual([]);
  });
});
describe('requests', () => {
  it('name their target so that a button is busy only for its own command', () => {
    expect(targetOf({ name: 'pause' })).toBe('pause');
    expect(targetOf({ name: 'takeover', room: 'b1' })).toBe('takeover:b1');
    expect(targetOf({ name: 'invite', room: 'main', child: 'c1' })).toBe('invite:main:c1');
    expect(targetOf(ackAlertRequest('a-7', 'b1'))).toBe('ackAlert:b1:a-7');
  });
  it('are built as the contract says', () => {
    expect(cueRequest()).toEqual({ name: 'cue', body: { kind: 'reanchor' } });
    expect(ackAlertRequest('a', null)).toEqual({ name: 'ackAlert', room: 'main', body: { alert_id: 'a' } });
    expect(breakoutRequest(['c1'])).toEqual({ name: 'openBreakout', body: { members: ['c1'] } });
  });
});
