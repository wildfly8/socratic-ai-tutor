import type { Alert, ClassInfo, Member, Room, View } from '../../../src/console/api/types';

export const member = (id: string, nickname: string, over: Partial<Member> = {}): Member => ({ id, nickname, present: true, eligible: true, released: false, ...over });

export const room = (id: string, over: Partial<Room> = {}): Room => ({
  id,
  kind: id === 'main' ? 'main' : 'breakout',
  mode: 'Live',
  floor: { holder: 'Free', nickname: null, since_s: 0 },
  lumi: 'listening',
  members: [member('c1', 'Ji-woo'), member('c2', 'Min-seo'), member('c3', 'Ha-eun', { eligible: false })],
  ladder: null,
  drift: [],
  ...over,
});

export const alert = (id: string, kind: Alert['kind'], over: Partial<Alert> = {}): Alert => ({
  id,
  kind,
  room: 'main',
  at: '2026-12-02T10:41:00-08:00',
  acknowledged: false,
  nickname: null,
  ...over,
});

export const classInfo = (over: Partial<ClassInfo> = {}): ClassInfo => ({
  status: 'Running',
  phase: { index: 1, kind: 'Activity', elapsed_s: 410, budget_s: 600 },
  remaining_s: 1480,
  ended_reason: null,
  ...over,
});

export const view = (over: Partial<View> = {}): View => ({
  class: classInfo(),
  teachers: [{ id: 'T-1', console_connected: true }],
  rooms: [room('main')],
  alerts: [],
  facilitator: { alive: true, heartbeat_age_s: 2 },
  ...over,
});

/** The view as the wire has it: a plain object, as a server would send it. */
export const wire = (v: View): unknown => {
  const copy = JSON.parse(JSON.stringify(v)) as { rooms: { lumi: unknown }[] };
  for (const r of copy.rooms) r.lumi = { state: r.lumi };
  return copy;
};
