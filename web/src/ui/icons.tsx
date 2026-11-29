/** Small inline pictograms (no image files, no icon font): the child reads pictures, not words. */

export function MicIcon({ slashed }: { slashed: boolean }) {
  return (
    <svg className="icon" viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <rect className="icon-fill" x="17" y="5" width="14" height="25" rx="7" />
      <path className="icon-stroke" d="M10 22c0 8 6 14 14 14s14-6 14-14M24 36v8M16 44h16" />
      {slashed ? <path className="icon-slash" d="M7 7l34 34" /> : null}
    </svg>
  );
}

export function PlayIcon() {
  return (
    <svg className="icon" viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <path className="icon-fill" d="M15 8l26 16-26 16z" />
    </svg>
  );
}

export function RetryIcon() {
  return (
    <svg className="icon" viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <path className="icon-stroke" d="M38 24a14 14 0 1 1-4.1-9.9M38 8v8h-8" />
    </svg>
  );
}

export function WifiOffIcon() {
  return (
    <svg className="icon" viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <path className="icon-stroke" d="M6 18c10-9 26-9 36 0M13 26c6-5 16-5 22 0M20 33c2.5-2 5.5-2 8 0" />
      <circle className="icon-fill" cx="24" cy="40" r="3" />
      <path className="icon-slash" d="M7 7l34 34" />
    </svg>
  );
}

/** Two tablets and an arrow between them: the lesson moved to the other one. */
export function TabletsIcon() {
  return (
    <svg className="icon" viewBox="0 0 64 48" aria-hidden="true" focusable="false">
      <rect className="icon-stroke" x="3" y="9" width="22" height="30" rx="4" />
      <rect className="icon-fill" x="39" y="9" width="22" height="30" rx="4" />
      <path className="icon-stroke" d="M28 24h8M32 19l5 5-5 5" />
    </svg>
  );
}

export function SleepIcon() {
  return (
    <svg className="icon" viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <path className="icon-fill" d="M30 6a18 18 0 1 0 12 30A14 14 0 0 1 30 6z" />
    </svg>
  );
}
