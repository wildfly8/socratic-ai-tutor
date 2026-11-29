import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import workletUrl from './audio/capture.worklet.ts?worker&url';
import { createWebAudio } from './audio/webaudio';
import { applyLanguage, takeToken } from './boot';
import { browserEnv } from './client/browser';
import { GatewaySession } from './client/session';
import { catalogs, pickLocale } from './i18n/messages';
import { gatewayUrl } from './protocol/url';
import { Uuid7Generator } from './protocol/uuid';
import { TalkController } from './screen/controller';
import { TalkScreen } from './ui/TalkScreen';
import './styles.css';

const token = takeToken(window);
const url = gatewayUrl(window.location);
const locale = pickLocale(navigator.languages);
const catalog = catalogs[locale];
applyLanguage(document, locale, catalog);

const audio = createWebAudio({
  AudioContextCtor: window.AudioContext ?? (window as unknown as { webkitAudioContext?: new () => AudioContext }).webkitAudioContext,
  mediaDevices: navigator.mediaDevices,
  workletUrl,
});
const ids = new Uuid7Generator();
const controller = new TalkController({
  audio,
  now: () => performance.now(),
  createSession: (onEvent) =>
    url === null || token === null ? null : new GatewaySession({ url, token, env: browserEnv(() => ids.next()), onEvent }),
});

// A lesson does not go on in the background: the microphone closes and the child taps to come back.
document.addEventListener('visibilitychange', () => {
  if (document.hidden) controller.pause();
});
window.addEventListener('pagehide', () => controller.pause());

const root = document.getElementById('root');
if (root !== null) {
  createRoot(root).render(
    <StrictMode>
      <TalkScreen controller={controller} catalog={catalog} />
    </StrictMode>,
  );
}
