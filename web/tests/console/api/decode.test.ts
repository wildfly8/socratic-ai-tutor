import { describe, expect, it } from 'vitest';
import { DecodeError, decodeMe, decodeViewMessage } from '../../../src/console/api/decode';
import { alert, member, room, view, wire } from '../support/data';

const decode = (v: unknown) => decodeViewMessage(v);
const places = (v: unknown): string => {
  try {
    decode(v);
  } catch (e) {
    return e instanceof DecodeError ? e.place : 'other';
  }
  return 'ok';
};

describe('decoding the view', () => {
  it('reads a whole view', () => {
    const v = view({ alerts: [alert('a1', 'safety_hold', { nickname: 'Ji-woo' })] });
    expect(decode(wire(v))).toEqual(v);
  });
  it('reads a part of a view and only that part', () => {
    expect(Object.keys(decode({ alerts: [] }))).toEqual(['alerts']);
    expect(Object.keys(decode({ facilitator: { alive: false, heartbeat_age_s: 40 } }))).toEqual(['facilitator']);
  });
  it('refuses a message with no part of a view', () => {
    expect(places({})).toBe('message');
    expect(places({ other: 1 })).toBe('message');
    expect(places([])).toBe('message');
    expect(places(null)).toBe('message');
    expect(places('x')).toBe('message');
  });
  it('names the place of what is wrong and never quotes it', () => {
    const bad = wire(view({ rooms: [room('main', { members: [member('c1', 'Qxc-name')] })] })) as { rooms: { members: { present: unknown }[] }[] };
    bad.rooms[0]!.members[0]!.present = 'yes';
    try {
      decode(bad);
      throw new Error('accepted');
    } catch (e) {
      expect((e as DecodeError).place).toBe('rooms[0].members[0].present');
      expect((e as Error).message).not.toContain('Qxc-name');
    }
  });
  it('refuses a value outside its closed set, a negative or fractional time, and a bad id', () => {
    const base = wire(view()) as Record<string, any>;
    const mutate = (f: (v: Record<string, any>) => void): unknown => {
      const copy = JSON.parse(JSON.stringify(base));
      f(copy);
      return copy;
    };
    expect(places(mutate((v) => (v.class.status = 'Paused')))).toBe('class.status');
    expect(places(mutate((v) => (v.class.phase.kind = 'Break')))).toBe('class.phase.kind');
    expect(places(mutate((v) => (v.class.phase.index = -1)))).toBe('class.phase.index');
    expect(places(mutate((v) => (v.class.phase.index = 1.5)))).toBe('class.phase.index');
    expect(places(mutate((v) => (v.class.remaining_s = -3)))).toBe('class.remaining_s');
    expect(places(mutate((v) => (v.class.remaining_s = Number.NaN)))).toBe('class.remaining_s');
    expect(places(mutate((v) => (v.rooms[0].mode = 'Open')))).toBe('rooms[0].mode');
    expect(places(mutate((v) => (v.rooms[0].floor.holder = 'Nobody')))).toBe('rooms[0].floor.holder');
    expect(places(mutate((v) => (v.rooms[0].lumi.state = 'asleep')))).toBe('rooms[0].lumi.state');
    expect(places(mutate((v) => (v.rooms[0].id = 'a b')))).toBe('rooms[0].id');
    expect(places(mutate((v) => (v.rooms[0].members[0].id = '')))).toBe('rooms[0].members[0].id');
    expect(places(mutate((v) => (v.rooms[0].members[0].nickname = 'x'.repeat(201))))).toBe('rooms[0].members[0].nickname');
    expect(places(mutate((v) => (v.teachers = {})))).toBe('teachers');
    expect(places(mutate((v) => (v.teachers[0].console_connected = 1)))).toBe('teachers[0].console_connected');
    expect(places(mutate((v) => (v.facilitator.alive = 'yes')))).toBe('facilitator.alive');
    expect(places(mutate((v) => (v.class.ended_reason = 'Boredom')))).toBe('class.ended_reason');
  });
  it('gives a room that does not say its kind the kind its id suggests', () => {
    const base = wire(view({ rooms: [room('main'), room('b1')] })) as { rooms: Record<string, unknown>[] };
    for (const r of base.rooms) delete r['kind'];
    expect(decode(base).rooms?.map((r) => r.kind)).toEqual(['main', 'breakout']);
  });
  it('never drops an alert for a kind it does not know, nor a drift for a label it does not know', () => {
    const base = wire(view({ alerts: [alert('a1', 'other')], rooms: [room('main', { drift: ['other'] })] })) as any;
    base.alerts[0].kind = 'something_new';
    base.rooms[0].drift = ['Dominance', 'something_new'];
    const out = decode(base);
    expect(out.alerts?.[0]?.kind).toBe('other');
    expect(out.rooms?.[0]?.drift).toEqual(['Dominance', 'other']);
  });
  it('refuses an alert whose time is not a time, and takes null for the optional things', () => {
    const base = wire(view({ alerts: [alert('a1', 'handed_back')] })) as any;
    base.alerts[0].at = 'yesterday';
    expect(places(base)).toBe('alerts[0].at');
    base.alerts[0].at = '2026-12-02T10:41:00-08:00';
    base.alerts[0].room = null;
    expect(decode(base).alerts?.[0]?.room).toBeNull();
    const rooms = wire(view()) as any;
    rooms.rooms[0].ladder = { rung: 2 };
    expect(decode(rooms).rooms?.[0]?.ladder).toEqual({ rung: 2, rungs: 4 });
  });
  it('has no place for what a child said: a field the contract does not have is dropped, not kept', () => {
    const base = wire(view()) as any;
    base.rooms[0].members[0].transcript = 'Qxc-canary-words';
    base.rooms[0].members[0].guardian_email = 'x@y';
    const text = JSON.stringify(decode(base));
    expect(text).not.toContain('Qxc-canary-words');
    expect(text).not.toContain('guardian');
  });
  it('limits the number of rooms, children and alerts', () => {
    const many = Array.from({ length: 31 }, (_, i) => room(`r${i}`));
    expect(places({ rooms: many })).toBe('rooms');
    expect(places({ alerts: Array.from({ length: 101 }, (_, i) => alert(`a${i}`, 'handed_back')) })).toBe('alerts');
  });
  it('reads who the operator is', () => {
    expect(decodeMe({ operator_id: 'T-1', classes: ['class-1'] })).toEqual({ operator_id: 'T-1', classes: ['class-1'] });
    expect(() => decodeMe({ operator_id: 'T 1', classes: [] })).toThrow(DecodeError);
    expect(() => decodeMe({ operator_id: 'T-1' })).toThrow(DecodeError);
  });
});
