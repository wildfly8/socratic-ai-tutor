import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { PortalApi, browserSend } from './api/client';
import { browserLocation } from './location';
import { PortalApp } from './ui/App';
import './portal.css';

const root = document.getElementById('root');
if (root !== null) {
  createRoot(root).render(
    <StrictMode>
      <PortalApp api={new PortalApi(browserSend)} location={browserLocation(window)} defaultTimeZone={Intl.DateTimeFormat().resolvedOptions().timeZone} />
    </StrictMode>,
  );
}
