import { useState } from 'react';
import type { Subject } from '../api/types';
import { format, t } from '../i18n/messages';
import { usePortal } from './context';
import { BackLink, Heading, LegalBlock, Loading, Result, okay, refused, type Outcome } from './shared';
import { useLoad } from './useLoad';

/** The safety notices that wait for the account holder: each is read and confirmed; no lesson starts before the last one is (specs/004-family FR-FAM-6, FAM-D7). */
export function SafetyScreen({ subject }: { subject: Subject }) {
  const { api, fail } = usePortal();
  const { state, reload } = useLoad(() => api.account(subject), [api, subject.kind, subject.kind === 'learner' ? subject.id : ''], fail);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(0);

  const confirm = (cause: string, left: number): void => {
    setBusy(true);
    api.acknowledge(subject, cause).then(
      (done) => {
        setBusy(false);
        setConfirmed((now) => now + 1);
        setOutcome(okay(done.pending_count === 0 && left === 1 ? 'allAcknowledged' : 'acknowledged'));
        reload();
      },
      (error: unknown) => {
        setBusy(false);
        fail(error);
        setOutcome(refused(error));
        reload();
      },
    );
  };

  return (
    <section data-testid="safety-screen">
      <Heading>{t.safetyTitle}</Heading>
      <Loading state={state} retry={reload}>
        {(learner) => {
          const pending = learner.safety.pending;
          return pending.length === 0 ? (
            <p data-testid="no-notices">{confirmed > 0 ? t.allAcknowledged : t.noNotices}</p>
          ) : (
            <>
              <LegalBlock id="safety_notice" />
              <ol className="notices">
                {pending.map((cause, index) => (
                  <li key={cause} className="notice" data-testid="notice">
                    <p>{format(t.noticeNumber, { n: index + 1, total: pending.length })}</p>
                    <button type="button" className="btn primary" disabled={busy} onClick={() => confirm(cause, pending.length)} data-testid="acknowledge">
                      {t.acknowledge}
                    </button>
                  </li>
                ))}
              </ol>
            </>
          );
        }}
      </Loading>
      <Result outcome={outcome} />
      <BackLink subject={subject} />
    </section>
  );
}
