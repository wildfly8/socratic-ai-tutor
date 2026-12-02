import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { ConsoleApi, browserSend } from './api/client';
import { browserCsrf } from './api/csrf';
import { pickLocale } from './i18n/messages';
import { browserLocation } from './location';
import { ConsoleApp } from './ui/App';
import './console.css';

const root = document.getElementById('root');
if (root !== null) {
  const api = new ConsoleApi(browserSend, browserCsrf(document));
  createRoot(root).render(
    <StrictMode>
      <ConsoleApp api={api} initialLocale={pickLocale(navigator.languages)} location={browserLocation(window)} />
    </StrictMode>,
  );
}
