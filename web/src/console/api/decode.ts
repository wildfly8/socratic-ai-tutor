/**
 * Decoders for what the console's API answers and streams. A decoder is total: every input gives a value or a `DecodeError` that names the
 * place in the shape and never quotes the input (a view holds children's nicknames; they must not end up in a message or a log).
 */

import {
  ALERT_KINDS,
  CLASS_STATUSES,
  DRIFT_KINDS,
  END_REASONS,
  FLOOR_HOLDERS,
  LUMI_STATES,
  PHASE_KINDS,
  ROOM_MODES,
  type Alert,
  type AlertKind,
  type ClassInfo,
  type DriftKind,
  type Facilitator,
  type Floor,
  type Ladder,
  type Me,
  type Member,
  type Phase,
  type Room,
  type Teacher,
  type ViewPatch,
} from './types';

export class DecodeError extends Error {
  readonly place: string;
  constructor(place: string) {
    super(`the message does not have the expected shape at ${place}`);
    this.name = 'DecodeError';
    this.place = place;
  }
}

export type Decoder<T> = (value: unknown, place: string) => T;

const fail = (place: string): never => {
  throw new DecodeError(place);
};

const MAX_TEXT = 200;
export const str: Decoder<string> = (value, place) => (typeof value === 'string' && value.length <= MAX_TEXT ? value : fail(place));
export const bool: Decoder<boolean> = (value, place) => (typeof value === 'boolean' ? value : fail(place));
/** A whole number of seconds or places: never negative, never fractional, never beyond what a class could last. */
export const count: Decoder<number> = (value, place) =>
  typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 && value <= 1_000_000 ? value : fail(place);
const number: Decoder<number> = (value, place) => (typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1_000_000 ? value : fail(place));

const id: Decoder<string> = (value, place) => (typeof value === 'string' && /^[A-Za-z0-9_.:-]{1,100}$/.test(value) ? value : fail(place));

const list =
  <T>(inner: Decoder<T>, max = 200): Decoder<T[]> =>
  (value, place) =>
    Array.isArray(value) && value.length <= max ? value.map((item, index) => inner(item, `${place}[${index}]`)) : fail(place);

const oneOf =
  <T extends string>(allowed: readonly T[]): Decoder<T> =>
  (value, place) =>
    typeof value === 'string' && (allowed as readonly string[]).includes(value) ? (value as T) : fail(place);

const objectOf = (value: unknown, place: string): Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : fail(place);

const field = (record: Record<string, unknown>, key: string): unknown => (Object.hasOwn(record, key) ? record[key] : undefined);

const absent = (value: unknown): boolean => value === undefined || value === null;

const phase: Decoder<Phase> = (value, place) => {
  const r = objectOf(value, place);
  return {
    index: count(field(r, 'index'), `${place}.index`),
    kind: oneOf(PHASE_KINDS)(field(r, 'kind'), `${place}.kind`),
    elapsed_s: number(field(r, 'elapsed_s'), `${place}.elapsed_s`),
    budget_s: number(field(r, 'budget_s'), `${place}.budget_s`),
  };
};

const classInfo: Decoder<ClassInfo> = (value, place) => {
  const r = objectOf(value, place);
  const reason = field(r, 'ended_reason');
  return {
    status: oneOf(CLASS_STATUSES)(field(r, 'status'), `${place}.status`),
    phase: absent(field(r, 'phase')) ? null : phase(field(r, 'phase'), `${place}.phase`),
    remaining_s: number(field(r, 'remaining_s'), `${place}.remaining_s`),
    ended_reason: absent(reason) ? null : oneOf(END_REASONS)(reason, `${place}.ended_reason`),
  };
};

const teacher: Decoder<Teacher> = (value, place) => {
  const r = objectOf(value, place);
  return { id: id(field(r, 'id'), `${place}.id`), console_connected: bool(field(r, 'console_connected'), `${place}.console_connected`) };
};

const member: Decoder<Member> = (value, place) => {
  const r = objectOf(value, place);
  return {
    id: id(field(r, 'id'), `${place}.id`),
    nickname: str(field(r, 'nickname'), `${place}.nickname`),
    present: bool(field(r, 'present'), `${place}.present`),
    eligible: bool(field(r, 'eligible'), `${place}.eligible`),
    released: bool(field(r, 'released'), `${place}.released`),
  };
};

const floor: Decoder<Floor> = (value, place) => {
  const r = objectOf(value, place);
  const nickname = field(r, 'nickname');
  return {
    holder: oneOf(FLOOR_HOLDERS)(field(r, 'holder'), `${place}.holder`),
    nickname: absent(nickname) ? null : str(nickname, `${place}.nickname`),
    since_s: number(field(r, 'since_s'), `${place}.since_s`),
  };
};

const ladder: Decoder<Ladder | null> = (value, place) => {
  if (absent(value)) return null;
  const r = objectOf(value, place);
  const rungs = field(r, 'rungs');
  return { rung: count(field(r, 'rung'), `${place}.rung`), rungs: absent(rungs) ? 4 : count(rungs, `${place}.rungs`) };
};

const drift: Decoder<DriftKind> = (value, place) =>
  typeof value === 'string' ? ((DRIFT_KINDS as readonly string[]).includes(value) ? (value as DriftKind) : 'other') : fail(place);

const room: Decoder<Room> = (value, place) => {
  const r = objectOf(value, place);
  const roomId = id(field(r, 'id'), `${place}.id`);
  const kind = field(r, 'kind');
  return {
    id: roomId,
    kind: absent(kind) ? (roomId === 'main' ? 'main' : 'breakout') : oneOf(['main', 'breakout'] as const)(kind, `${place}.kind`),
    mode: oneOf(ROOM_MODES)(field(r, 'mode'), `${place}.mode`),
    floor: floor(field(r, 'floor'), `${place}.floor`),
    lumi: oneOf(LUMI_STATES)(objectOf(field(r, 'lumi'), `${place}.lumi`)['state'], `${place}.lumi.state`),
    members: list(member)(field(r, 'members'), `${place}.members`),
    ladder: ladder(field(r, 'ladder'), `${place}.ladder`),
    drift: list(drift, 20)(field(r, 'drift') ?? [], `${place}.drift`),
  };
};

const alertKind = (value: unknown, place: string): AlertKind =>
  typeof value === 'string' ? ((ALERT_KINDS as readonly string[]).includes(value) ? (value as AlertKind) : 'other') : fail(place);

const alert: Decoder<Alert> = (value, place) => {
  const r = objectOf(value, place);
  const at = str(field(r, 'at'), `${place}.at`);
  if (Number.isNaN(Date.parse(at))) fail(`${place}.at`);
  const roomId = field(r, 'room');
  const nickname = field(r, 'nickname');
  return {
    id: id(field(r, 'id'), `${place}.id`),
    kind: alertKind(field(r, 'kind'), `${place}.kind`),
    room: absent(roomId) ? null : id(roomId, `${place}.room`),
    at,
    acknowledged: bool(field(r, 'acknowledged'), `${place}.acknowledged`),
    nickname: absent(nickname) ? null : str(nickname, `${place}.nickname`),
  };
};

const facilitator: Decoder<Facilitator> = (value, place) => {
  const r = objectOf(value, place);
  return { alive: bool(field(r, 'alive'), `${place}.alive`), heartbeat_age_s: number(field(r, 'heartbeat_age_s'), `${place}.heartbeat_age_s`) };
};

/** One message of the stream: an object with at least one of the view's five parts; each part present is decoded whole. */
export function decodeViewMessage(value: unknown): ViewPatch {
  const r = objectOf(value, 'message');
  const patch: ViewPatch = {};
  if (!absent(field(r, 'class'))) patch.class = classInfo(field(r, 'class'), 'class');
  if (!absent(field(r, 'teachers'))) patch.teachers = list(teacher, 20)(field(r, 'teachers'), 'teachers');
  if (!absent(field(r, 'rooms'))) patch.rooms = list(room, 30)(field(r, 'rooms'), 'rooms');
  if (!absent(field(r, 'alerts'))) patch.alerts = list(alert, 100)(field(r, 'alerts'), 'alerts');
  if (!absent(field(r, 'facilitator'))) patch.facilitator = facilitator(field(r, 'facilitator'), 'facilitator');
  if (Object.keys(patch).length === 0) fail('message');
  return patch;
}

export function decodeMe(value: unknown): Me {
  const r = objectOf(value, 'me');
  return { operator_id: id(field(r, 'operator_id'), 'me.operator_id'), classes: list(id, 100)(field(r, 'classes'), 'me.classes') };
}
