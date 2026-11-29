/**
 * The messages of specs/006-voice/contracts/voice-protocol.md, tablet side. Wire fields are snake_case; the values here
 * are camelCase. Audio travels in binary frames and has no message type.
 */

export type GatewayState = 'listening' | 'thinking' | 'speaking';
export type CloseReason = 'fenced' | 'ended' | 'error';

/** gateway to tablet */
export interface StateMessage {
  readonly type: 'state';
  readonly state: GatewayState;
}
export interface DisplayMessage {
  readonly type: 'display';
  readonly pictureAssetId: string | null; // null clears the picture
}
export interface ClosedMessage {
  readonly type: 'closed';
  readonly reason: CloseReason;
}
export type GatewayMessage = StateMessage | DisplayMessage | ClosedMessage;

/** tablet to gateway: `hello` is the first text frame of a connection, `talk_button` the tap-to-talk fallback. */
export interface Hello {
  readonly type: 'hello';
  readonly sessionToken: string;
  readonly connectionId: string;
}
export interface TalkButton {
  readonly type: 'talk_button';
  readonly down: boolean;
}
export type TabletMessage = Hello | TalkButton;
