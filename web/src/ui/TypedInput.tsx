import type { FormEvent, KeyboardEvent } from 'react';
import type { Catalog } from '../i18n/messages';
import { MAX_TEXT_CHARS } from '../protocol/limits';
import { textError } from '../protocol/encode';

export interface Draft {
  readonly text: string;
  /** Some of it was pasted or dropped in: the tutoring service reads such a message with less trust (FR-VOX-13). */
  readonly pasted: boolean;
}

export const EMPTY_DRAFT: Draft = { text: '', pasted: false };

/**
 * Typed input (FR-VOX-13, VOX-D24): one message at a time, sent with the button or with Enter (Shift and Enter start a new
 * line; a key that is part of composing text never sends). The draft is the page's to hold, so that it survives a dropped
 * connection; it is cleared only when the message has gone. A message the gateway would refuse cannot be sent: the button
 * is off for white space, and the field takes no more than the limit.
 */
export function TypedInput({
  draft,
  onDraft,
  enabled,
  problem,
  onSubmit,
  catalog,
}: {
  draft: Draft;
  onDraft: (draft: Draft) => void;
  enabled: boolean;
  /** Why the last attempt did not go, shown until the learner edits the draft. */
  problem: 'too_long' | 'not_sent' | null;
  onSubmit: () => void;
  catalog: Catalog;
}) {
  const sendable = enabled && textError(draft.text) === null;
  const change = (text: string, pasted: boolean): void => onDraft({ text, pasted: text === '' ? false : draft.pasted || pasted });
  const submit = (event: FormEvent): void => {
    event.preventDefault();
    if (sendable) onSubmit();
  };
  const key = (event: KeyboardEvent<HTMLTextAreaElement>): void => {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    if (sendable) onSubmit();
  };
  const markPasted = (): void => onDraft({ ...draft, pasted: true });
  return (
    <form className="typed" data-testid="typed-form" onSubmit={submit}>
      <label htmlFor="typed-text">{catalog.typeLabel}</label>
      <div className="typed-row">
        <textarea
          id="typed-text"
          data-testid="typed-text"
          rows={2}
          maxLength={MAX_TEXT_CHARS}
          autoComplete="off"
          spellCheck
          disabled={!enabled}
          aria-describedby={problem === null ? 'typed-help' : 'typed-help typed-problem'}
          value={draft.text}
          onChange={(event) => {
            const inserted = (event.nativeEvent as InputEvent).inputType ?? '';
            change(event.target.value, inserted.startsWith('insertFromPaste') || inserted.startsWith('insertFromDrop') || inserted === 'insertFromYank');
          }}
          onPaste={markPasted}
          onDrop={markPasted}
          onKeyDown={key}
        />
        <button type="submit" className="send" data-testid="send" disabled={!sendable}>
          {catalog.send}
        </button>
      </div>
      <p id="typed-help" className="help">{catalog.typeHelp}</p>
      {problem === null ? null : (
        <p id="typed-problem" className="problem" role="alert" data-testid="typed-problem">
          {problem === 'too_long' ? catalog.typeTooLong : catalog.typeNotSent}
        </p>
      )}
    </form>
  );
}
