/** Putting the stream's messages together into the console's view, and reading it: who is shown as what. */

import type { Alert, AlertKind, Member, Room, View, ViewPatch } from '../api/types';
import { FACILITATOR_LOST_AFTER_S } from './constants';

/** The view, when every one of its parts has arrived at least once. A message may carry some parts only: a part replaces what was held. */
export function completeView(held: ViewPatch): View | null {
  const { class: info, teachers, rooms, alerts, facilitator } = held;
  if (info === undefined || teachers === undefined || rooms === undefined || alerts === undefined || facilitator === undefined) return null;
  return { class: info, teachers, rooms, alerts, facilitator };
}

export const mergePatch = (held: ViewPatch, patch: ViewPatch): ViewPatch => ({ ...held, ...patch });

/** How old the facilitator's heartbeat is now: the age the server told, and the time that has passed since it told it. */
export const heartbeatAge = (view: View, secondsSinceView: number): number => view.facilitator.heartbeat_age_s + Math.max(0, secondsSinceView);

/** Whether Lumi is in the room: the server says so, and its heartbeat is not older than R. An ended class has no facilitator to lose. */
export function facilitatorAlive(view: View, secondsSinceView: number): boolean {
  if (view.class.status === 'Ended' || view.class.status === 'Open') return true;
  return view.facilitator.alive && heartbeatAge(view, secondsSinceView) <= FACILITATOR_LOST_AFTER_S;
}

export type Severity = 'critical' | 'notice';
/** A safety hold, a lost breakout and a lost facilitator cannot wait; a hand-back needs the teacher too but the room is already in their hands. */
export const severityOf = (kind: AlertKind): Severity => (kind === 'safety_hold' || kind === 'breakout_ack_lost' || kind === 'facilitator_lost' ? 'critical' : 'notice');

export const LOCAL_FACILITATOR_ALERT = 'local-facilitator-lost';

/** The alerts that still need the teacher: not acknowledged (by the server or by this console), the critical ones first, then the newest. */
export function openAlerts(view: View, acked: ReadonlySet<string>): Alert[] {
  return view.alerts
    .filter((alert) => !alert.acknowledged && !acked.has(alert.id))
    .sort((a, b) => rank(a) - rank(b) || Date.parse(b.at) - Date.parse(a.at));
}
const rank = (alert: Alert): number => (severityOf(alert.kind) === 'critical' ? 0 : 1);

export const answeredAlerts = (view: View, acked: ReadonlySet<string>): Alert[] =>
  view.alerts.filter((alert) => alert.acknowledged || acked.has(alert.id)).sort((a, b) => Date.parse(b.at) - Date.parse(a.at));

export type ChildStatus = 'away' | 'released' | 'notEligible' | 'ready';
export function childStatus(member: Member): ChildStatus {
  if (!member.present) return 'away';
  if (member.released) return 'released';
  if (!member.eligible) return 'notEligible';
  return 'ready';
}

export interface RosterRow {
  member: Member;
  room: Room;
  status: ChildStatus;
  hasFloor: boolean;
}

export function rosterRows(view: View): RosterRow[] {
  return view.rooms.flatMap((room) =>
    room.members.map((member) => ({
      member,
      room,
      status: childStatus(member),
      hasFloor: room.floor.holder === 'Child' && room.floor.nickname === member.nickname,
    })),
  );
}

/** Whether the room needs the teacher's hands: it is not live, or a drift is open, or a ladder runs. */
export const roomNeedsTeacher = (room: Room): boolean => room.mode === 'HandedBack' || room.mode === 'SafetyHold';

export const isOpenBreakout = (room: Room): boolean => room.kind === 'breakout';
