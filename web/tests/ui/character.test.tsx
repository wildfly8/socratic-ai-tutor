// @vitest-environment jsdom
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { PHASES } from '../../src/screen/state';
import { Character } from '../../src/ui/Character';

afterEach(cleanup);

describe('the character', () => {
  for (const phase of PHASES) {
    it(`is drawn for ${phase} from the same parts, marked with the phase that the styles pose it by`, () => {
      const { container } = render(<Character phase={phase} />);
      const svg = container.querySelector('svg')!;
      expect(svg.getAttribute('data-phase')).toBe(phase);
      expect(svg.getAttribute('aria-hidden')).toBe('true');
      for (const part of ['.body', '.ear', '.eye-white', '.pupil', '.lid', '.mouth-smile', '.mouth-open', '.dots', '.waves-listen', '.waves-speak']) {
        expect(svg.querySelector(part), part).not.toBeNull();
      }
    });
  }
  it('says nothing: no text, no title, no link, no image file, no external reference', () => {
    const { container } = render(<Character phase="speaking" />);
    expect(container.textContent).toBe('');
    expect(container.querySelectorAll('text, title, tspan, a, image, use, foreignObject, script, style').length).toBe(0);
    expect(container.innerHTML).not.toMatch(/https?:|href=|xlink|url\(/);
  });
});
