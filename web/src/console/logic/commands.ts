/**
 * Which command the teacher may give now, and why not when not. The server decides in the end (a command the aggregate refuses comes back as
 * `409` with a code); the console does not offer what the view already shows to be refused, and says why in words.
 */

import type { CommandRequest, Member, Room, View } from '../api/types';
import type { MessageKey } from '../i18n/messages';
import { CUE_KIND } from './constants';
import { childStatus } from './view';

export type Availability = { ok: true } | { ok: false; why: MessageKey };
const yes: Availability = { ok: true };
const no = (why: MessageKey): Availability => ({ ok: false, why });

const live = (view: View): boolean => view.class.status === 'Running' || view.class.status === 'Closing';

export function canStart(view: View): Availability {
  if (view.class.status !== 'Open') return no('why_not_open');
  if (view.teachers.length === 0 || !view.teachers.every((teacher) => teacher.console_connected)) return no('why_console_missing');
  return yes;
}

export function canPause(view: View): Availability {
  if (!live(view)) return no('why_not_running');
  return view.rooms.some((room) => room.mode === 'Live') ? yes : no('why_nothing_to_pause');
}

export function canResume(view: View): Availability {
  if (!live(view)) return no('why_not_running');
  return view.rooms.some((room) => room.mode === 'Paused' || room.mode === 'HandedBack' || room.mode === 'SafetyHold') ? yes : no('why_nothing_to_resume');
}

export function canSkip(view: View): Availability {
  if (view.class.status !== 'Running') return no('why_not_running_skip');
  if (view.class.phase !== null && view.class.phase.kind === 'Close') return no('why_last_phase');
  return yes;
}

export function canCue(view: View): Availability {
  return view.class.status === 'Running' ? yes : no('why_not_running');
}

export function canEnd(view: View): Availability {
  return view.class.status === 'Ended' ? no('why_ended') : yes;
}

export function canTakeOver(view: View, room: Room): Availability {
  if (view.class.status === 'Ended' || view.class.status === 'Open') return no('why_not_running');
  return room.mode === 'TakenOver' ? no('why_already_taken') : yes;
}

export function canRelease(view: View, room: Room): Availability {
  if (view.class.status === 'Ended') return no('why_ended');
  return room.mode === 'TakenOver' ? yes : no('why_not_taken');
}

export function canInvite(view: View, room: Room, member: Member): Availability {
  if (!live(view)) return no('why_not_running');
  if (room.mode !== 'Live') return no('why_room_not_live');
  return childStatus(member) === 'ready' ? yes : no('why_child_not_invitable');
}

export function canRemove(view: View): Availability {
  return view.class.status === 'Ended' ? no('why_ended') : yes;
}

/** A breakout needs children who are in the main room, present, eligible and not released, and a running class. */
export function breakoutCandidates(view: View): Member[] {
  const main = view.rooms.find((room) => room.kind === 'main');
  return main === undefined ? [] : main.members.filter((member) => childStatus(member) === 'ready');
}

export function canOpenBreakout(view: View): Availability {
  if (view.class.status !== 'Running') return no('why_not_running');
  return breakoutCandidates(view).length >= 1 ? yes : no('why_no_candidates');
}

/** The rooms the console acknowledges every ACK_EVERY_S: each open breakout, or, with none, the main room (a breakout opens only on a current acknowledgement). */
export function heartbeatTargets(view: View): string[] {
  if (!live(view)) return [];
  const breakouts = view.rooms.filter((room) => room.kind === 'breakout').map((room) => room.id);
  if (breakouts.length > 0) return breakouts;
  const main = view.rooms.find((room) => room.kind === 'main');
  return main === undefined ? [] : [main.id];
}

/** What one command is about, as a word: a button is busy while its own command is on its way and no other. */
export function targetOf(request: CommandRequest): string {
  return [request.name, request.room, request.child, request.body?.['alert_id']].filter((part) => part !== undefined).join(':');
}

export const cueRequest = (): CommandRequest => ({ name: 'cue', body: { kind: CUE_KIND } });
export const ackAlertRequest = (alertId: string, room: string | null): CommandRequest => ({ name: 'ackAlert', room: room ?? 'main', body: { alert_id: alertId } });
export const breakoutRequest = (members: readonly string[]): CommandRequest => ({ name: 'openBreakout', body: { members } });

/** The command's key (its cause): unique to the act, kept for a retry of it. */
export type NewKey = () => string;
export const browserKey: NewKey = () => `c-${crypto.randomUUID()}`;
