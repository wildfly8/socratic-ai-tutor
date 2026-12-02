/**
 * What the teacher console reads and may send (specs/011-facilitation/contracts/teacher-console-api.md). The view is the console's whole
 * picture of one class: the roster as nickname, presence and eligibility, the floor, Lumi's state, the plan position, the alerts. It holds no
 * transcript, no progress, no household datum, no consent evidence; the types have no field for any of them.
 */

export type ClassStatus = 'Open' | 'Running' | 'Closing' | 'Ended';
export const CLASS_STATUSES: readonly ClassStatus[] = ['Open', 'Running', 'Closing', 'Ended'];
export type PhaseKind = 'WarmUp' | 'Activity' | 'Review' | 'Close';
export const PHASE_KINDS: readonly PhaseKind[] = ['WarmUp', 'Activity', 'Review', 'Close'];
export type RoomMode = 'Live' | 'Paused' | 'TakenOver' | 'HandedBack' | 'SafetyHold';
export const ROOM_MODES: readonly RoomMode[] = ['Live', 'Paused', 'TakenOver', 'HandedBack', 'SafetyHold'];
export type FloorHolder = 'Free' | 'Child' | 'Lumi' | 'Teacher';
export const FLOOR_HOLDERS: readonly FloorHolder[] = ['Free', 'Child', 'Lumi', 'Teacher'];
export type LumiState = 'idle' | 'speaking' | 'listening' | 'held' | 'handed_back' | 'lost';
export const LUMI_STATES: readonly LumiState[] = ['idle', 'speaking', 'listening', 'held', 'handed_back', 'lost'];
export type DriftKind = 'Dominance' | 'Silence' | 'OffTopic' | 'Overrun' | 'TeacherCue' | 'other';
export const DRIFT_KINDS: readonly DriftKind[] = ['Dominance', 'Silence', 'OffTopic', 'Overrun', 'TeacherCue'];
/** A kind that this console does not know is shown as `other`: an alert is never dropped for its name. */
export type AlertKind = 'handed_back' | 'safety_hold' | 'breakout_ack_lost' | 'facilitator_lost' | 'other';
export const ALERT_KINDS: readonly AlertKind[] = ['handed_back', 'safety_hold', 'breakout_ack_lost', 'facilitator_lost'];
export type EndReason = 'Completed' | 'TimeBudget' | 'TeacherEnded' | 'Abandoned';
export const END_REASONS: readonly EndReason[] = ['Completed', 'TimeBudget', 'TeacherEnded', 'Abandoned'];

export interface Phase {
  index: number;
  kind: PhaseKind;
  elapsed_s: number;
  budget_s: number;
}

export interface ClassInfo {
  status: ClassStatus;
  phase: Phase | null;
  remaining_s: number;
  ended_reason: EndReason | null;
}

export interface Teacher {
  id: string;
  console_connected: boolean;
}

export interface Member {
  id: string; // the class's own id for the participant (pseudonymous): the path of a command about a child
  nickname: string;
  present: boolean;
  eligible: boolean;
  released: boolean;
}

export interface Floor {
  holder: FloorHolder;
  nickname: string | null; // only when a child holds it
  since_s: number;
}

export interface Ladder {
  rung: number;
  rungs: number;
}

export interface Room {
  id: string;
  kind: 'main' | 'breakout';
  mode: RoomMode;
  floor: Floor;
  lumi: LumiState;
  members: Member[];
  ladder: Ladder | null;
  drift: DriftKind[];
}

export interface Alert {
  id: string;
  kind: AlertKind;
  room: string | null;
  at: string; // an ISO time with its offset; the console shows it in Pacific time
  acknowledged: boolean;
  nickname: string | null; // the roster nickname of an attributed flag; null for an unknown speaker
}

export interface Facilitator {
  alive: boolean;
  heartbeat_age_s: number;
}

export interface View {
  class: ClassInfo;
  teachers: Teacher[];
  rooms: Room[];
  alerts: Alert[];
  facilitator: Facilitator;
}

/** A message of the stream is the whole view or some of its parts; a part that is present replaces what the console held for it. */
export type ViewPatch = Partial<View>;

export interface Me {
  operator_id: string;
  classes: string[];
}

/** The commands of the console API and the room or child they are about. The body of each is closed. */
export type CommandName =
  | 'start'
  | 'pause'
  | 'resume'
  | 'skip'
  | 'cue'
  | 'end'
  | 'takeover'
  | 'release'
  | 'invite'
  | 'remove'
  | 'ack'
  | 'ackAlert'
  | 'openBreakout';

export interface CommandRequest {
  name: CommandName;
  room?: string;
  child?: string;
  body?: Readonly<Record<string, string | readonly string[]>>;
}

export type Cancel = () => void;

export interface StreamHandlers {
  onOpen(): void;
  onSignal(): void; // a keepalive comment: the stream is alive
  onMessage(message: unknown): void;
}

export interface ConsolePorts {
  me(): Promise<Me>;
  command(classId: string, request: CommandRequest, key: string): Promise<void>;
  /** Reads the view of one class until the stream ends or `abort` fires; rejects with an `ApiError` when it cannot be opened or breaks. */
  watch(classId: string, handlers: StreamHandlers, abort: AbortSignal): Promise<void>;
}
