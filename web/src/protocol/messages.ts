/**
 * The messages of specs/006-voice/contracts/voice-protocol.md, client side. Wire fields are snake_case; the values here
 * are camelCase. Audio travels in binary frames and has no message type.
 */

export type GatewayState = 'listening' | 'thinking' | 'speaking';
export type CloseReason = 'fenced' | 'ended' | 'error';
export type Speaker = 'tutor' | 'learner';
/** How a learner's contribution was made. (A Stop is a contribution too, but it has no words and no caption.) */
export type Modality = 'voice' | 'typed';

/** gateway to client */
export interface StateMessage {
  readonly type: 'state';
  readonly state: GatewayState;
}
/**
 * The words of one turn, for the learner's own screen (VOX-D24): the tutor's committed text, or what the learner said or
 * typed as the gateway took it down. A learner's caption says how it was made; a tutor's says nothing (`modality` is null).
 */
export interface CaptionMessage {
  readonly type: 'caption';
  readonly speaker: Speaker;
  readonly id: string;
  readonly text: string;
  readonly modality: Modality | null;
}
export interface ClosedMessage {
  readonly type: 'closed';
  readonly reason: CloseReason;
}
export type GatewayMessage = StateMessage | CaptionMessage | ClosedMessage;

/**
 * client to gateway: `hello` is the first text frame of a connection, `talk_button` the hold-to-talk control, `text` one
 * typed message (not keystrokes) and `stop` the Stop control.
 */
export interface Hello {
  readonly type: 'hello';
  readonly sessionToken: string;
  readonly connectionId: string;
}
export interface TalkButton {
  readonly type: 'talk_button';
  readonly down: boolean;
}
export interface TextMessage {
  readonly type: 'text';
  readonly text: string;
  /** Some of it was pasted: the tutoring service reads such a message with less trust (001 TUT-D7). */
  readonly pasted: boolean;
}
export interface StopMessage {
  readonly type: 'stop';
}
export type TabletMessage = Hello | TalkButton | TextMessage | StopMessage;
