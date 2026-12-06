/**
 * The mark of the Socratic AI Tutor: a bust of Socrates in line art (domed brow, wide nose, full beard), drawn inline from the
 * original paths below (no image file, no font, no address). It is decoration only: hidden from assistive technology, with no text
 * of its own, and it always sits beside the words. The owner asked for it on 2026-12-06 (VOX-D27, amending VOX-D25).
 */
export function SocratesMark() {
  return (
    <svg className="socrates" viewBox="0 0 120 120" aria-hidden="true" focusable="false">
      <path className="mk-skin" d="M31 56C28 30 43 15 60 15s32 15 29 41l-2 12c-3 12-14 20-27 20S36 80 33 68z" />
      <path className="mk-line" d="M32 52c-7-1-8 11-1 13M88 52c7-1 8 11 1 13" />
      <path className="mk-ink" d="M33 62c-4 24 8 44 27 45s31-21 27-45c-4 14-13 21-27 21S37 76 33 62z" />
      <path className="mk-skin" d="M45 71c6-5 12-3 15 1 3-4 9-6 15-1-6 8-12 6-15 5-3 1-9 3-15-5z" />
      <path className="mk-line" d="M44 44c5-4 9-4 13 1M63 45c4-5 8-5 13-1M46 31c9-5 19-5 28 0M60 47c-4 9-6 14-3 18 2 3 8 3 10 0" />
      <circle className="mk-ink" cx="50" cy="51" r="2.6" />
      <circle className="mk-ink" cx="70" cy="51" r="2.6" />
    </svg>
  );
}
