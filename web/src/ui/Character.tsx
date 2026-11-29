import type { Phase } from '../screen/state';

/**
 * The tutor's character, drawn here and nowhere else (no image file, no font). A friendly round creature, not a person
 * (constitution I: the tutor never claims to be one); the real character is the owner's to choose with the educators
 * (`001` TUT-Q5), and this is the placeholder that the choice replaces. Every state is told by the pose alone (eyes, ears,
 * mouth, a few shapes), so it reads with the motion switched off; the motion that `styles.css` adds is only a bonus and
 * stops under `prefers-reduced-motion`. It carries no text.
 */
export function Character({ phase }: { phase: Phase }) {
  return (
    <svg className="character" data-phase={phase} viewBox="0 0 240 240" aria-hidden="true" focusable="false">
      <ellipse className="shadow" cx="120" cy="226" rx="62" ry="8" />
      <g className="sway">
        <g className="ears">
          <ellipse className="ear ear-left" cx="74" cy="56" rx="21" ry="40" />
          <ellipse className="ear ear-right" cx="166" cy="56" rx="21" ry="40" />
          <ellipse className="ear-inner ear-left" cx="74" cy="60" rx="10" ry="24" />
          <ellipse className="ear-inner ear-right" cx="166" cy="60" rx="10" ry="24" />
        </g>
        <ellipse className="body" cx="120" cy="134" rx="86" ry="86" />
        <ellipse className="belly" cx="120" cy="164" rx="46" ry="38" />
        <g className="face">
          <g className="eye eye-left">
            <ellipse className="eye-white" cx="90" cy="116" rx="19" ry="22" />
            <circle className="pupil" cx="90" cy="118" r="10" />
            <circle className="glint" cx="94" cy="112" r="3.2" />
            <rect className="lid" x="68" y="92" width="44" height="48" rx="22" />
            <path className="closed-eye" d="M71 118q19 15 38 0" />
          </g>
          <g className="eye eye-right">
            <ellipse className="eye-white" cx="150" cy="116" rx="19" ry="22" />
            <circle className="pupil" cx="150" cy="118" r="10" />
            <circle className="glint" cx="154" cy="112" r="3.2" />
            <rect className="lid" x="128" y="92" width="44" height="48" rx="22" />
            <path className="closed-eye" d="M131 118q19 15 38 0" />
          </g>
          <circle className="cheek" cx="64" cy="146" r="11" />
          <circle className="cheek" cx="176" cy="146" r="11" />
          <path className="mouth mouth-smile" d="M101 146q19 20 38 0" />
          <ellipse className="mouth mouth-open" cx="120" cy="154" rx="15" ry="12" />
        </g>
        <g className="dots">
          <circle cx="198" cy="84" r="5" />
          <circle cx="212" cy="62" r="7" />
          <circle cx="222" cy="34" r="10" />
        </g>
      </g>
      <g className="waves waves-listen">
        <path className="wave" d="M22 110q-14 24 0 48" />
        <path className="wave" d="M8 98q-26 36 0 72" />
        <path className="wave" d="M218 110q14 24 0 48" />
        <path className="wave" d="M232 98q26 36 0 72" />
      </g>
      <g className="waves waves-speak">
        <path className="wave" d="M26 150q-12 14 0 28" />
        <path className="wave" d="M10 140q-24 24 0 48" />
        <path className="wave" d="M214 150q12 14 0 28" />
        <path className="wave" d="M230 140q24 24 0 48" />
      </g>
    </svg>
  );
}
