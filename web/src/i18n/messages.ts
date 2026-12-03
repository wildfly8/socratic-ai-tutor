/**
 * Every string that the talk screen can show or say, in Korean first and English (`ko`, `en`); no string is written in a
 * component. The child cannot read yet, so the screen is understood without any of them: they are for the grown-up
 * (a lesson that moved to another tablet, a connection that cannot be made, a microphone that is not allowed) and for
 * assistive technology (the state of the character, the buttons). The tutor's own words are never shown.
 */

export type Locale = 'ko' | 'en';

export const MESSAGE_KEYS = [
  'appName',
  'start',
  'talk',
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
  'pictureCard',
] as const;
export type MessageKey = (typeof MESSAGE_KEYS)[number];
export type Catalog = Readonly<Record<MessageKey, string>>;

export const ko: Catalog = {
  appName: 'Socratic AI Tutor',
  start: '눌러서 시작해요',
  talk: '누르고 말해요',
  micOn: '마이크가 켜져 있어요',
  micOff: '마이크가 꺼져 있어요',
  statusIdle: '시작할 준비가 됐어요',
  statusConnecting: '연결하는 중이에요',
  statusListening: '듣고 있어요',
  statusThinking: '생각하고 있어요',
  statusSpeaking: '말하고 있어요',
  fenced: '이 수업은 다른 태블릿에서 계속되고 있어요',
  offline: '연결이 끊어졌어요. 다시 연결하고 있어요',
  offlineGaveUp: '연결할 수 없어요. 보호자께 알려 주세요',
  blocked: '마이크를 사용할 수 없어요. 보호자께서 마이크 사용을 허용해 주세요',
  ended: '수업이 끝났어요. 수고했어요!',
  retry: '다시 시도하기',
  pictureCard: '그림 카드',
};

export const en: Catalog = {
  appName: 'Socratic AI Tutor',
  start: 'Tap to start',
  talk: 'Hold to talk',
  micOn: 'The microphone is on',
  micOff: 'The microphone is off',
  statusIdle: 'Ready to start',
  statusConnecting: 'Connecting',
  statusListening: 'Listening',
  statusThinking: 'Thinking',
  statusSpeaking: 'Speaking',
  fenced: 'This lesson is continuing on another tablet',
  offline: 'The connection was lost. Trying to reconnect',
  offlineGaveUp: 'We could not connect. Please tell a grown-up',
  blocked: 'The microphone is not available. A grown-up needs to allow it',
  ended: 'The lesson is over. Well done!',
  retry: 'Try again',
  pictureCard: 'Picture card',
};

export const catalogs: Readonly<Record<Locale, Catalog>> = { ko, en };

/** Korean, unless the first language of the browser that the screen has a catalog for is English. */
export function pickLocale(languages: readonly string[] | undefined): Locale {
  for (const language of languages ?? []) {
    const primary = language.toLowerCase().split('-')[0];
    if (primary === 'ko') return 'ko';
    if (primary === 'en') return 'en';
  }
  return 'ko';
}
