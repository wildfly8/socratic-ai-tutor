/**
 * The console's state machine: what the stream told, what is in flight, what the teacher has just been told. A reducer, so that every
 * way the console can be wrong (a lost stream, a message that cannot be read, a command refused, a command repeated) is a state with a
 * test, not an accident of a component.
 */

import { ApiError } from '../api/client';
import { decodeViewMessage, DecodeError } from '../api/decode';
import type { Alert, CommandRequest, View, ViewPatch } from '../api/types';
import type { MessageKey } from '../i18n/messages';
import { messageKeyFor } from './errors';
import { severityOf, completeView, mergePatch } from './view';
import { targetOf } from './commands';

export type StreamStatus = 'connecting' | 'live' | 'lost';

export interface Outcome {
  kind: 'ok' | 'error';
  key: MessageKey;
}

export interface Announcement {
  seq: number;
  urgency: 'assertive' | 'polite';
  key: MessageKey;
  alertId: string | null;
}

export interface ConsoleState {
  stream: StreamStatus;
  attempts: number; // failed attempts to open or keep the stream since it was last good
  held: ViewPatch;
  viewAt: number; // when (ms) the last view message arrived
  signalAt: number; // when (ms) the stream last showed a sign of life
  unreadable: number; // messages that could not be read since the last one that could
  seen: ReadonlySet<string>; // alert ids that have been announced
  acked: ReadonlySet<string>; // alert ids that this console has acknowledged and the server accepted
  pending: ReadonlySet<string>; // commands on their way, by target
  outcome: Outcome | null; // the last command's result
  announcement: Announcement | null;
  heartbeatFailing: boolean;
}

export const initialState = (now: number): ConsoleState => ({
  stream: 'connecting',
  attempts: 0,
  held: {},
  viewAt: now,
  signalAt: now,
  unreadable: 0,
  seen: new Set(),
  acked: new Set(),
  pending: new Set(),
  outcome: null,
  announcement: null,
  heartbeatFailing: false,
});

export type Action =
  | { type: 'opened'; at: number }
  | { type: 'signal'; at: number }
  | { type: 'message'; at: number; message: unknown }
  | { type: 'lost'; at: number }
  | { type: 'connecting' }
  | { type: 'sent'; request: CommandRequest }
  | { type: 'done'; request: CommandRequest }
  | { type: 'failed'; request: CommandRequest; error: unknown }
  | { type: 'heartbeat'; ok: boolean }
  | { type: 'clearOutcome' };

const without = (set: ReadonlySet<string>, value: string): Set<string> => {
  const next = new Set(set);
  next.delete(value);
  return next;
};
const withAdded = (set: ReadonlySet<string>, value: string): Set<string> => new Set(set).add(value);

const alertKey = (alert: Alert): MessageKey => `announce_${alert.kind}` as MessageKey;

/** What to say, at once, about the alerts that this console has not announced yet: the most urgent first, and loudly if it cannot wait. */
function announceNew(state: ConsoleState, view: View | null): { seen: ReadonlySet<string>; announcement: Announcement | null } {
  if (view === null) return { seen: state.seen, announcement: state.announcement };
  const fresh = view.alerts.filter((alert) => !state.seen.has(alert.id));
  if (fresh.length === 0) return { seen: state.seen, announcement: state.announcement };
  const seen = new Set(state.seen);
  for (const alert of fresh) seen.add(alert.id);
  const open = fresh.filter((alert) => !alert.acknowledged);
  const top = open.find((alert) => severityOf(alert.kind) === 'critical') ?? open[0];
  if (top === undefined) return { seen, announcement: state.announcement };
  const seq = (state.announcement?.seq ?? 0) + 1;
  return { seen, announcement: { seq, urgency: severityOf(top.kind) === 'critical' ? 'assertive' : 'polite', key: alertKey(top), alertId: top.id } };
}

export function reduce(state: ConsoleState, action: Action): ConsoleState {
  switch (action.type) {
    case 'connecting':
      return state.stream === 'lost' ? state : { ...state, stream: 'connecting' };
    case 'opened': {
      const back: Announcement | null =
        state.stream === 'lost' ? { seq: (state.announcement?.seq ?? 0) + 1, urgency: 'polite', key: 'announce_stream_back', alertId: null } : state.announcement;
      return { ...state, stream: 'live', attempts: 0, signalAt: action.at, announcement: back, outcome: back === state.announcement ? state.outcome : null };
    }
    case 'signal':
      return { ...state, signalAt: action.at };
    case 'lost': {
      const seq = (state.announcement?.seq ?? 0) + 1;
      const first = state.stream !== 'lost';
      return {
        ...state,
        stream: 'lost',
        attempts: state.attempts + 1,
        announcement: first ? { seq, urgency: 'polite', key: 'announce_stream_lost', alertId: null } : state.announcement,
        outcome: first ? null : state.outcome, // what is new is said before what was said
      };
    }
    case 'message': {
      let patch: ViewPatch;
      try {
        patch = decodeViewMessage(action.message);
      } catch (error) {
        if (!(error instanceof DecodeError)) throw error;
        return { ...state, signalAt: action.at, unreadable: state.unreadable + 1 };
      }
      const held = mergePatch(state.held, patch);
      const base: ConsoleState = { ...state, held, viewAt: action.at, signalAt: action.at, unreadable: 0, stream: 'live' };
      const said = announceNew(base, completeView(held));
      return { ...base, seen: said.seen, announcement: said.announcement, outcome: said.announcement === state.announcement ? state.outcome : null };
    }
    case 'sent':
      return { ...state, pending: withAdded(state.pending, targetOf(action.request)), outcome: null };
    case 'done': {
      const target = targetOf(action.request);
      const acked = action.request.name === 'ackAlert' && typeof action.request.body?.['alert_id'] === 'string' ? withAdded(state.acked, action.request.body['alert_id']) : state.acked;
      const quiet = action.request.name === 'ack';
      return { ...state, pending: without(state.pending, target), acked, outcome: quiet ? state.outcome : { kind: 'ok', key: `done_${action.request.name}` as MessageKey } };
    }
    case 'failed':
      return { ...state, pending: without(state.pending, targetOf(action.request)), outcome: { kind: 'error', key: messageKeyFor(action.error) } };
    case 'heartbeat':
      return state.heartbeatFailing === !action.ok ? state : { ...state, heartbeatFailing: !action.ok };
    case 'clearOutcome':
      return { ...state, outcome: null };
  }
}

export const viewOf = (state: ConsoleState): View | null => completeView(state.held);
export const isApiError = (error: unknown): error is ApiError => error instanceof ApiError;
