import { useEffect, useRef, useState } from 'react';
import type { Availability } from '../logic/commands';
import { breakoutCandidates, breakoutRequest, canCue, canEnd, canOpenBreakout, canSkip, canStart, cueRequest } from '../logic/commands';
import { useClass } from './context';
import { CommandButton } from './shared';

function EndConfirm({ onDone }: { onDone: () => void }) {
  const { t, send } = useClass();
  const cancel = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    cancel.current?.focus();
  }, []);
  return (
    <div className="confirm" role="group" aria-labelledby="end-title" data-testid="end-confirm">
      <h3 id="end-title">{t.endConfirmTitle}</h3>
      <p>{t.endConfirmBody}</p>
      <div className="actions">
        <button type="button" className="btn" ref={cancel} onClick={onDone} data-testid="end-cancel">
          {t.cancel}
        </button>
        <button
          type="button"
          className="btn danger"
          data-testid="end-yes"
          onClick={() => {
            void send({ name: 'end' }).then(onDone);
          }}
        >
          {t.endConfirmYes}
        </button>
      </div>
    </div>
  );
}

function BreakoutForm() {
  const { t, view, send } = useClass();
  const [picked, setPicked] = useState<readonly string[]>([]);
  const candidates = breakoutCandidates(view);
  const valid = picked.filter((id) => candidates.some((member) => member.id === id));
  const request = breakoutRequest(valid);
  const base = canOpenBreakout(view);
  const availability: Availability = !base.ok ? base : valid.length === 0 ? { ok: false, why: 'why_pick_children' } : base;
  const submit = (): void => {
    if (!availability.ok) return;
    void send(request).then((ok) => {
      if (ok) setPicked([]);
    });
  };
  return (
    <form
      className="breakout"
      aria-labelledby="breakout-title"
      data-testid="breakout-form"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <h3 id="breakout-title">{t.breakoutTitle}</h3>
      <p className="hint">{t.breakoutHint}</p>
      <fieldset className="choices">
        <legend>{t.breakoutMembers}</legend>
        {candidates.map((member) => (
          <label className="option" key={member.id}>
            <input
              type="checkbox"
              name="member"
              value={member.id}
              checked={valid.includes(member.id)}
              onChange={(event) => setPicked(event.target.checked ? [...valid, member.id] : valid.filter((id) => id !== member.id))}
            />
            <span>{member.nickname}</span>
          </label>
        ))}
      </fieldset>
      <CommandButton
        label={t.breakoutOpen}
        availability={availability}
        request={request}
        testid="cmd-open-breakout"
        onPress={submit}
      />
    </form>
  );
}

/** The commands of the whole class: start, next step, bring the room back, a breakout, and the end (which asks first). */
export function CommandsPanel() {
  const { t, view } = useClass();
  const [ending, setEnding] = useState(false);
  return (
    <section className="panel" aria-labelledby="commands-heading" data-testid="commands">
      <h2 id="commands-heading">{t.commandsTitle}</h2>
      <div className="command-grid">
        <CommandButton label={t.cmd_start} availability={canStart(view)} request={{ name: 'start' }} tone="primary" testid="cmd-start" />
        <CommandButton label={t.cmd_skip} availability={canSkip(view)} request={{ name: 'skip' }} testid="cmd-skip" />
        <CommandButton label={t.cmd_cue} availability={canCue(view)} request={cueRequest()} testid="cmd-cue" />
        <CommandButton label={t.cmd_end} availability={canEnd(view)} request={{ name: 'end' }} tone="danger-outline" testid="cmd-end" onPress={() => setEnding(true)} />
      </div>
      {ending ? <EndConfirm onDone={() => setEnding(false)} /> : null}
      {view.class.status === 'Running' ? <BreakoutForm /> : null}
    </section>
  );
}
