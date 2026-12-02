import { useEffect, useId, useRef, type ReactNode } from 'react';
import type { CommandRequest } from '../api/types';
import type { Availability } from '../logic/commands';
import { useClass } from './context';

/** The heading of a screen: it takes the focus when the screen appears, so that a keyboard or a screen reader starts at the top of what is new. */
export function Heading({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    ref.current?.focus();
  }, []);
  return (
    <h1 ref={ref} tabIndex={-1} className="title">
      {children}
    </h1>
  );
}

export function DraftBadge({ label, long }: { label: string; long: string }) {
  return (
    <span className="draft" data-testid="draft-badge" title={long}>
      {label}
    </span>
  );
}

interface ButtonProps {
  label: string; // the visible words
  name?: string; // the accessible name, when the visible words need the thing they are about (a child, a room)
  availability: Availability;
  request: CommandRequest;
  tone?: 'plain' | 'primary' | 'danger' | 'danger-outline' | 'quiet';
  testid: string;
  onPress?: () => void; // instead of sending: a command that first asks (`end`, `remove`)
  whyVisible?: boolean; // the reason is read by a screen reader and shown on hover when false
}

/**
 * A command's button. A command that cannot be given now is `aria-disabled`, not `disabled`: it stays in the keyboard's order and says why
 * (the reason is the button's description), where a disabled button would vanish for a keyboard and a screen reader. A command that is
 * on its way is disabled in the same way, so that a second press is not a second command.
 */
export function CommandButton({ label, name, availability, request, tone = 'plain', testid, onPress, whyVisible = true }: ButtonProps) {
  const { t, send, busy } = useClass();
  const reason = useId();
  const working = busy(request);
  const blocked = !availability.ok || working;
  return (
    <>
      <button
        type="button"
        className={`btn ${tone}`}
        aria-disabled={blocked ? 'true' : undefined}
        aria-label={name}
        aria-describedby={availability.ok ? undefined : reason}
        title={availability.ok ? undefined : t[availability.why]}
        data-testid={testid}
        onClick={() => {
          if (blocked) return;
          if (onPress !== undefined) onPress();
          else void send(request);
        }}
      >
        {label}
      </button>
      {availability.ok ? null : (
        <span id={reason} className={whyVisible ? 'why' : 'sr-only'}>
          {t[availability.why]}
        </span>
      )}
    </>
  );
}
