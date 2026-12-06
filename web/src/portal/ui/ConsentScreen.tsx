import { useState } from 'react';
import type { ConsentView, Processor, Subject, Texts } from '../api/types';
import { t } from '../i18n/messages';
import { CORE, RESEARCH, holderOf, initialForm, missing, scopeOrder, setScope, shownProcessors, toBody, type ConsentForm, type Holder, type Mode } from '../logic/consent';
import { messageKeyFor } from '../logic/errors';
import { usePortal } from './context';
import { BackLink, Heading, LegalBlock, Loading, Result, legalTitle, okay, refused, type Outcome } from './shared';
import { useLoad } from './useLoad';

/** One processor, as the processor registry gives it: nothing here is the portal's own claim about a company (specs/004-family FAM-D11). */
function ProcessorCard({ processor }: { processor: Processor }) {
  return (
    <li className="processor" data-testid="processor">
      <dl className="facts">
        <dt>{t.processorName}</dt>
        <dd lang="en">{processor.processor}</dd>
        <dt>{t.processorEntity}</dt>
        <dd lang="en">{processor.legal_entity}</dd>
        <dt>{t.processorRegion}</dt>
        <dd lang="en">{processor.region}</dd>
        <dt>{t.processorPurpose}</dt>
        <dd lang="en">{processor.purpose}</dd>
        <dt>{t.processorData}</dt>
        <dd lang="en">{processor.data_categories.join(', ')}</dd>
        <dt>{t.processorRetention}</dt>
        <dd lang="en" data-testid="retention">
          {processor.retention === '' ? t.retentionNotStated : processor.retention}
        </dd>
      </dl>
    </li>
  );
}

const MISSING_TEXT = { notice: 'missingNotice', disclosure: 'missingDisclosure', assent: 'missingAssent', verification: 'missingVerification' } as const;

interface FormProps {
  subject: Subject;
  holder: Holder;
  view: ConsentView;
  texts: Texts;
  mode: Mode;
  onDone: (outcome: Outcome) => void;
}

/** The form that gives consent (a first time, or again after a withdrawal) or changes what was given (and renews it when the list of companies changed). */
function ConsentFormView({ subject, holder, view, texts, mode, onDone }: FormProps) {
  const { api, fail } = usePortal();
  const [form, setForm] = useState<ConsentForm>(() => initialForm(mode === 'update' ? view.consent.scopes : []));
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [busy, setBusy] = useState(false);
  const lacking = missing(form, mode, holder);
  const body = toBody(form, view.offer, mode, holder);
  const processors = shownProcessors(view.offer, form.scopes);

  const submit = (): void => {
    if (body === null) return;
    setBusy(true);
    const sent = mode === 'grant' ? api.grantConsent(subject, body) : api.updateConsent(subject, body);
    sent.then(
      () => {
        setBusy(false);
        onDone(okay(mode === 'grant' ? 'consentRecorded' : 'consentUpdated'));
      },
      (error: unknown) => {
        setBusy(false);
        fail(error);
        const key = messageKeyFor(error);
        // what was read is not what is true any more: the texts and the list are read again, and nothing stays ticked
        if (key === 'state_notice_changed' || key === 'state_disclosure_changed') onDone({ kind: 'error', key });
        else setOutcome(refused(error));
      },
    );
  };

  return (
    <form
      className="form"
      data-testid="consent-form"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <LegalBlock id="ai_notice" />
      <label className="option check">
        <input type="checkbox" checked={form.noticeRead} onChange={(event) => setForm({ ...form, noticeRead: event.target.checked })} data-testid="notice-read" />
        <span>{t.noticeReadLabel}</span>
      </label>
      <LegalBlock id={holder === 'guardian' ? 'consent_intro_guardian' : 'consent_intro_adult'} />
      <fieldset className="field" data-testid="scopes">
        <legend>{t.scopesTitle}</legend>
        {scopeOrder(view.offer.scopes).map((scope) => (
          <div key={scope} className="scope">
            <label className="option check">
              <input
                type="checkbox"
                checked={form.scopes.includes(scope)}
                disabled={scope === CORE}
                onChange={(event) => setForm(setScope(form, scope, event.target.checked))}
                data-testid={`scope-${scope}`}
              />
              <span>{legalTitle(texts, `consent_${scope}`)}</span>
            </label>
            <LegalBlock id={`consent_${scope}`} titled={false} />
            {holder === 'guardian' && scope === RESEARCH && form.scopes.includes(RESEARCH) ? (
              <div className="assent">
                <LegalBlock id="minor_assent" headingLevel={3} />
                <label className="option check">
                  <input type="checkbox" checked={form.assent} onChange={(event) => setForm({ ...form, assent: event.target.checked })} data-testid="assent" />
                  <span>{t.researchAssentLabel}</span>
                </label>
              </div>
            ) : null}
          </div>
        ))}
      </fieldset>
      <LegalBlock id="disclosure_intro" />
      <ul className="processors" data-testid="processors">
        {processors.map((processor) => (
          <ProcessorCard key={processor.entry_hash} processor={processor} />
        ))}
      </ul>
      <label className="option check">
        <input type="checkbox" checked={form.disclosureRead} onChange={(event) => setForm({ ...form, disclosureRead: event.target.checked })} data-testid="disclosure-read" />
        <span>{t.disclosureReadLabel}</span>
      </label>
      {mode === 'grant' && holder === 'guardian' ? (
        <div className="field">
          <label htmlFor="evidence">{t.verificationLabel}</label>
          <input
            id="evidence"
            type="text"
            value={form.evidenceRef}
            maxLength={100}
            autoComplete="off"
            aria-describedby="evidence-help"
            data-testid="evidence"
            onChange={(event) => setForm({ ...form, evidenceRef: event.target.value })}
          />
          <div id="evidence-help">
            <LegalBlock id="verification_help" titled={false} />
          </div>
        </div>
      ) : null}
      {lacking.length > 0 ? (
        <ul className="hint" data-testid="lacking">
          {lacking.map((what) => (
            <li key={what}>{t[MISSING_TEXT[what]]}</li>
          ))}
        </ul>
      ) : null}
      <div className="actions">
        <button type="submit" className="btn primary" disabled={body === null || busy} data-testid="submit-consent">
          {mode === 'grant' ? t.giveConsent : t.saveChoices}
        </button>
      </div>
      <Result outcome={outcome} />
    </form>
  );
}

export function ConsentScreen({ subject }: { subject: Subject }) {
  const { api, refreshTexts, fail } = usePortal();
  const holder = holderOf(subject);
  const { state, reload } = useLoad(async () => ({ view: await api.consentView(subject), texts: await refreshTexts() }), [api, subject.kind, subject.kind === 'learner' ? subject.id : ''], fail);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [round, setRound] = useState(0); // a new form, with nothing ticked, after every change and after a list that changed

  const withdraw = (): void => {
    setBusy(true);
    api.revokeConsent(subject).then(
      () => {
        setBusy(false);
        setConfirming(false);
        setOutcome(okay('consentWithdrawn'));
        setRound((now) => now + 1);
        reload();
      },
      (error: unknown) => {
        setBusy(false);
        fail(error);
        setOutcome(refused(error));
      },
    );
  };

  return (
    <section data-testid="consent-screen">
      <Heading>{t.consentTitle}</Heading>
      <Loading state={state} retry={reload}>
        {({ view, texts }) => {
          const status = view.consent.status;
          const mode: Mode = status === 'granted' ? 'update' : 'grant';
          const done = (result: Outcome): void => {
            setOutcome(result);
            setRound((now) => now + 1);
            reload();
          };
          const statusLine = { none: t.consentNoneLine, granted: t.consentGivenLine, revoked: t.consentRevokedLine, deleted: t.state_consent_deleted }[status];
          return (
            <>
              <p data-testid="consent-status">{statusLine}</p>
              {status === 'deleted' ? null : (
                <>
                  {view.consent.reconsent_needed ? (
                    <p className="note attention" role="status" data-testid="reconsent">
                      {t.reconsentBanner}
                    </p>
                  ) : null}
                  {status === 'granted' ? (
                    <p data-testid="scopes-given">
                      <span>{t.consentScopesGiven}</span> <strong>{view.consent.scopes.map((scope) => legalTitle(texts, `consent_${scope}`)).join(', ')}</strong>
                    </p>
                  ) : null}
                  <ConsentFormView key={`${round}-${mode}-${view.offer.ai_notice_version}`} subject={subject} holder={holder} view={view} texts={texts} mode={mode} onDone={done} />
                  {status === 'granted' ? (
                    <section className="panel" aria-labelledby="withdraw-heading">
                      <h2 id="withdraw-heading">{t.withdrawConsent}</h2>
                      <LegalBlock id="revocation_info" titled={false} />
                      {confirming ? (
                        <div className="actions">
                          <button type="button" className="btn danger" disabled={busy} onClick={withdraw} data-testid="confirm-withdraw">
                            {t.confirmWithdraw}
                          </button>
                          <button type="button" className="btn" onClick={() => setConfirming(false)}>
                            {t.cancel}
                          </button>
                        </div>
                      ) : (
                        <button type="button" className="btn danger-outline" onClick={() => setConfirming(true)} data-testid="withdraw">
                          {t.withdrawConsent}
                        </button>
                      )}
                    </section>
                  ) : null}
                </>
              )}
            </>
          );
        }}
      </Loading>
      <Result outcome={outcome} />
      <BackLink subject={subject} />
    </section>
  );
}
