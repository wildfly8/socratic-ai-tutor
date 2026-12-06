import { useState, type FormEvent } from 'react';
import type { EnrolmentOptions, PortalPorts, Texts } from '../api/types';
import { t, type MessageKey } from '../i18n/messages';
import { CHANNELS, adultBody, emptySignUp, householdBody, type Declared, type SignUpForm } from '../logic/declaration';
import { Heading, LegalView, Loading, Result, refused, type Outcome } from './shared';
import { useLoad } from './useLoad';

const DECLARED: Readonly<Record<Declared, MessageKey>> = { 'under-13': 'declaredUnder13', minor: 'declaredMinor', adult: 'declaredAdult' };
const CHANNEL_TEXT: Readonly<Record<(typeof CHANNELS)[number], MessageKey>> = { email: 'channelEmail', sms: 'channelSms' };

/** What the deployment admits (FAM-D34): nothing, until its owner says so. */
const isOpen = (enrolment: EnrolmentOptions): boolean => enrolment.open && enrolment.bands.length > 0 && enrolment.jurisdictions.length > 0;

function Declaration({ api, enrolment, texts, defaultTimeZone, onSignedIn }: { api: PortalPorts; enrolment: EnrolmentOptions; texts: Texts; defaultTimeZone: string; onSignedIn: () => void }) {
  const [form, setForm] = useState<SignUpForm>(() => emptySignUp(defaultTimeZone));
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [busy, setBusy] = useState(false);
  const offered: Declared[] = ['under-13', ...(['minor', 'adult'] as const).filter((band) => enrolment.bands.includes(band))];
  const body = adultBody(form) ?? householdBody(form);
  const change = (changes: Partial<SignUpForm>): void => setForm((now) => ({ ...now, ...changes }));

  const submit = (event: FormEvent): void => {
    event.preventDefault();
    const adult = adultBody(form);
    const household = householdBody(form);
    if (adult === null && household === null) return;
    setBusy(true);
    setOutcome(null);
    (adult !== null ? api.enrolAdult(adult) : api.enrolHousehold(household!)).then(
      () => {
        setBusy(false);
        onSignedIn();
      },
      (error: unknown) => {
        setBusy(false);
        setOutcome(refused(error));
      },
    );
  };

  const declared = form.declared;
  const nicknameBad = outcome !== null && outcome.kind === 'error' && outcome.key === 'state_nickname_invalid';
  return (
    <form className="form" onSubmit={submit} data-testid="signup-form" noValidate>
      <fieldset className="field">
        <legend>{t.whoLabel}</legend>
        <div className="options">
          {offered.map((choice) => (
            <label key={choice} className="option">
              <input type="radio" name="declared" value={choice} checked={declared === choice} onChange={() => change({ declared: choice })} data-testid={`declared-${choice}`} />
              <span>{t[DECLARED[choice]]}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <LegalView text={texts.texts['declaration_help']} id="declaration_help" headingLevel={3} />
      {declared === 'under-13' ? <LegalView text={texts.texts['under_13_refusal']} id="under_13_refusal" /> : null}
      {declared === 'minor' || declared === 'adult' ? (
        <>
          <div className="field">
            <label htmlFor="signup-nickname">{declared === 'adult' ? t.yourNicknameLabel : t.learnerNicknameLabel}</label>
            <input
              id="signup-nickname"
              type="text"
              value={form.nickname}
              maxLength={40}
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              aria-describedby="signup-nickname-hint"
              aria-invalid={nicknameBad ? 'true' : 'false'}
              data-testid="signup-nickname"
              onChange={(event) => change({ nickname: event.target.value })}
            />
            <p id="signup-nickname-hint" className="hint">
              {t.nicknameHint}
            </p>
          </div>
          <div className="field">
            <label htmlFor="signup-jurisdiction">{t.jurisdictionLabel}</label>
            <select id="signup-jurisdiction" value={form.jurisdiction} onChange={(event) => change({ jurisdiction: event.target.value })} data-testid="signup-jurisdiction">
              <option value="">{t.choose}</option>
              {enrolment.jurisdictions.map((jurisdiction) => (
                <option key={jurisdiction} value={jurisdiction}>
                  {jurisdiction}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="signup-zone">{t.timeZoneLabel}</label>
            <input
              id="signup-zone"
              type="text"
              value={form.timeZone}
              maxLength={64}
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              aria-describedby="signup-zone-hint"
              data-testid="signup-zone"
              onChange={(event) => change({ timeZone: event.target.value })}
            />
            <p id="signup-zone-hint" className="hint">
              {t.timeZoneHint}
            </p>
          </div>
          <div className="field">
            <label htmlFor="signup-channel">{t.contactChannelLabel}</label>
            <select id="signup-channel" value={form.channel} onChange={(event) => change({ channel: event.target.value === '' ? '' : (event.target.value as (typeof CHANNELS)[number]) })} data-testid="signup-channel">
              <option value="">{t.choose}</option>
              {CHANNELS.map((channel) => (
                <option key={channel} value={channel}>
                  {t[CHANNEL_TEXT[channel]]}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="signup-contact">{t.contactAddressLabel}</label>
            <input
              id="signup-contact"
              type="text"
              value={form.contact}
              maxLength={254}
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              aria-describedby="signup-contact-hint"
              data-testid="signup-contact"
              onChange={(event) => change({ contact: event.target.value })}
            />
            <p id="signup-contact-hint" className="hint">
              {t.contactHint}
            </p>
          </div>
          <LegalView text={texts.texts['data_minimisation']} id="data_minimisation" headingLevel={3} />
          <div className="actions">
            <button type="submit" className="btn primary" disabled={body === null || busy} data-testid="signup-submit">
              {declared === 'adult' ? t.createAdultAccount : t.createHouseholdAccount}
            </button>
          </div>
        </>
      ) : null}
      <Result outcome={outcome} />
    </form>
  );
}

/**
 * Creating an account (specs/004-family FAM-D34): the declaration of an age band, a country and a time zone, never a birth date. An adult
 * signs up for themself; a guardian signs up for a learner aged 13 to 17; a learner under 13 is refused before anything is sent. What is
 * open is the deployment's: while it admits nothing, the screen says so and asks for nothing.
 */
export function SignUp({ api, defaultTimeZone, onSignedIn, onBack }: { api: PortalPorts; defaultTimeZone: string; onSignedIn: () => void; onBack: () => void }) {
  const { state, reload } = useLoad(async () => ({ options: await api.signInOptions(), texts: await api.texts() }), [api], () => undefined);
  return (
    <section data-testid="signup">
      <Heading>{t.signUpTitle}</Heading>
      <p>{t.signUpIntro}</p>
      <Loading state={state} retry={reload}>
        {({ options, texts }) =>
          isOpen(options.enrolment) ? (
            <Declaration api={api} enrolment={options.enrolment} texts={texts} defaultTimeZone={defaultTimeZone} onSignedIn={onSignedIn} />
          ) : (
            <div data-testid="signup-closed">
              <p>{t.signUpClosedNote}</p>
              <LegalView text={texts.texts['not_open_yet']} id="not_open_yet" />
            </div>
          )
        }
      </Loading>
      <p>
        <button type="button" className="btn" onClick={onBack} data-testid="back-to-signin">
          {t.backToSignIn}
        </button>
      </p>
    </section>
  );
}
