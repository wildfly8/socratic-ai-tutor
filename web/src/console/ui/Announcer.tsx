import type { Announcement, Outcome } from '../logic/state';
import type { Catalog } from '../i18n/messages';

/**
 * The two live regions of the screen. They are on the page from the first moment, empty, so that what is put into them is read out: an
 * announcement that cannot wait (a safety hold, a lost breakout, a lost facilitator) is said at once and over what is being read; everything
 * else (a command's result, the connection coming back) waits its turn. They are visually hidden: what they say is also on the screen.
 */
export function Announcer({ t, outcome, announcement }: { t: Catalog; outcome: Outcome | null; announcement: Announcement | null }) {
  const urgent = announcement !== null && announcement.urgency === 'assertive';
  const polite = outcome !== null ? t[outcome.key] : announcement !== null && !urgent ? t[announcement.key] : '';
  return (
    <>
      <div className="sr-only" role="alert" aria-live="assertive" aria-atomic="true" data-testid="assertive-region" key="assertive">
        {urgent ? t[announcement.key] : ''}
      </div>
      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true" data-testid="polite-region" key="polite">
        {polite}
      </div>
    </>
  );
}

/** A command's result, in plain sight: what was done, or what was refused. */
export function Result({ t, outcome }: { t: Catalog; outcome: Outcome | null }) {
  if (outcome === null) return <div className="result-slot" />;
  return (
    <div className="result-slot">
      <div className={`result ${outcome.kind === 'ok' ? 'ok' : 'bad'}`} data-testid="result">
        <p>{t[outcome.key]}</p>
      </div>
    </div>
  );
}
