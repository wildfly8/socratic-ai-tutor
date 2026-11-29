import type { KeyboardEvent, PointerEvent } from 'react';
import type { Catalog } from '../i18n/messages';
import { MicIcon } from './icons';

/**
 * The tap-to-talk fallback (VOX-D7): held down, the child is speaking whatever the gateway's detector says; let go, the
 * utterance ends. It works by touch, mouse and keyboard (space or enter), and lets go when the pointer is cancelled by the
 * system, when it loses capture, and when it loses focus, so that a button can never stay held. A picture, not a word.
 */
export function TalkButton({
  held,
  enabled,
  catalog,
  onDown,
  onUp,
}: {
  held: boolean;
  enabled: boolean;
  catalog: Catalog;
  onDown: () => void;
  onUp: () => void;
}) {
  const press = (event: PointerEvent<HTMLButtonElement>): void => {
    if (event.pointerType === 'mouse' && event.button !== 0) return;
    try {
      event.currentTarget.setPointerCapture(event.pointerId); // the release is heard even if the finger slides off the button
    } catch {
      /* not every environment can capture */
    }
    onDown();
  };
  const key = (down: boolean) => (event: KeyboardEvent<HTMLButtonElement>): void => {
    if (event.key !== ' ' && event.key !== 'Enter') return;
    event.preventDefault();
    if (down) {
      if (!event.repeat) onDown();
    } else {
      onUp();
    }
  };
  return (
    <button
      type="button"
      className="talk"
      data-testid="talk"
      aria-label={catalog.talk}
      aria-pressed={held}
      disabled={!enabled}
      onPointerDown={press}
      onPointerUp={onUp}
      onPointerCancel={onUp}
      onLostPointerCapture={onUp}
      onKeyDown={key(true)}
      onKeyUp={key(false)}
      onBlur={onUp}
      onContextMenu={(event) => event.preventDefault()}
    >
      <MicIcon slashed={false} />
    </button>
  );
}
