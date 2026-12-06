/** The one pictogram of the talk screen, drawn inline (no image file, no icon font). It always sits beside a text label. */

export function MicIcon({ slashed }: { slashed: boolean }) {
  return (
    <svg className="icon" viewBox="0 0 48 48" aria-hidden="true" focusable="false">
      <rect className="icon-fill" x="17" y="5" width="14" height="25" rx="7" />
      <path className="icon-stroke" d="M10 22c0 8 6 14 14 14s14-6 14-14M24 36v8M16 44h16" />
      {slashed ? <path className="icon-slash" d="M7 7l34 34" /> : null}
    </svg>
  );
}
