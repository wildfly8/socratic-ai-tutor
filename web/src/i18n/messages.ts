/**
 * Every string that the talk screen can show or say, in one English catalog; no string is written in a component
 * (`tests/ui/hygiene.test.ts` checks it). The screen is for adults and teenagers who reason aloud with a Socratic tutor: the
 * labels are plain words, the states are named for the eye and for a screen reader alike, and the tutor's own words appear
 * only in the transcript, which the learner chooses to show (VOX-D24, VOX-D25).
 *
 * `Locale` and `pickLocale` are not the talk screen's: the family portal (004) still has two languages and takes its locale
 * type and its picker from here until it has its own. The talk screen speaks English only.
 */

export const MESSAGE_KEYS = [
  'appName',
  'start',
  'talk',
  'talkHelp',
  'stop',
  'stopping',
  'micOn',
  'micOff',
  'statusIdle',
  'statusConnecting',
  'statusListening',
  'statusThinking',
  'statusSpeaking',
  'fenced',
  'offline',
  'offlineGaveUp',
  'blocked',
  'ended',
  'retry',
  'retryMic',
  'transcript',
  'transcriptEmpty',
  'speakerTutor',
  'speakerLearner',
  'viaTyped',
  'typeLabel',
  'typeHelp',
  'typeTooLong',
  'typeNotSent',
  'send',
  'windowLabel',
  'windowQuick',
  'windowStandard',
  'windowPatient',
] as const;
export type MessageKey = (typeof MESSAGE_KEYS)[number];
export type Catalog = Readonly<Record<MessageKey, string>>;

export const en: Catalog = {
  appName: 'Socratic AI Tutor',
  start: 'Start',
  talk: 'Hold to talk',
  talkHelp: 'Speak and pause when you have finished, or hold the button (or the Space key while it is focused) for as long as you speak.',
  stop: 'Stop',
  stopping: 'Ending the lesson',
  micOn: 'Microphone on',
  micOff: 'Microphone off',
  statusIdle: 'Ready to start',
  statusConnecting: 'Connecting',
  statusListening: 'Listening',
  statusThinking: 'Thinking',
  statusSpeaking: 'Speaking',
  fenced: 'This lesson is continuing in another window. You can close this one.',
  offline: 'The connection was lost. Reconnecting.',
  offlineGaveUp: 'The connection could not be restored.',
  blocked: 'The microphone is not available. You can type your replies instead, or allow the microphone and try again.',
  ended: 'The lesson has ended.',
  retry: 'Try again',
  retryMic: 'Try the microphone again',
  transcript: 'Transcript',
  transcriptEmpty: 'Nothing has been said yet.',
  speakerTutor: 'Tutor',
  speakerLearner: 'You',
  viaTyped: 'typed',
  typeLabel: 'Type a message',
  typeHelp: 'Enter sends the message. Shift and Enter start a new line.',
  typeTooLong: 'That message is too long. Please keep it under 2,000 characters.',
  typeNotSent: 'That message was not sent. Check the connection and try again.',
  send: 'Send',
  windowLabel: 'How long should the tutor wait when you pause?',
  windowQuick: 'Quick',
  windowStandard: 'Standard',
  windowPatient: 'Patient',
};

/** The only catalog of the talk screen. */
export const catalog: Catalog = en;

// --- for the family portal (004), which has not yet its own ---------------------------------------------------------------

export type Locale = 'ko' | 'en';

/** Korean, unless the first language of the browser that the portal has a catalog for is English. */
export function pickLocale(languages: readonly string[] | undefined): Locale {
  for (const language of languages ?? []) {
    const primary = language.toLowerCase().split('-')[0];
    if (primary === 'ko') return 'ko';
    if (primary === 'en') return 'en';
  }
  return 'ko';
}
