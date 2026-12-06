import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import type { CaptionMessage } from '../../src/protocol/messages';
import { EMPTY_TRANSCRIPT, MAX_TRANSCRIPT_ENTRIES, appendCaption, type TranscriptEntry } from '../../src/screen/transcript';

const tutor = (id: string, text = 'A question?'): CaptionMessage => ({ type: 'caption', speaker: 'tutor', id, text, modality: null });
const learner = (id: string, text = 'An answer.', modality: 'voice' | 'typed' = 'voice'): CaptionMessage => ({ type: 'caption', speaker: 'learner', id, text, modality });

describe('appendCaption', () => {
  it('adds a caption at the end, as it came, in the order the gateway sent them', () => {
    const entries = [tutor('e-1', 'Why?'), learner('u-1', 'Because.', 'typed'), tutor('e-2', 'And then?')].reduce(appendCaption, EMPTY_TRANSCRIPT);
    expect(entries).toEqual([
      { speaker: 'tutor', id: 'e-1', text: 'Why?', modality: null },
      { speaker: 'learner', id: 'u-1', text: 'Because.', modality: 'typed' },
      { speaker: 'tutor', id: 'e-2', text: 'And then?', modality: null },
    ]);
  });
  it('does not change the transcript it is given', () => {
    const before = appendCaption(EMPTY_TRANSCRIPT, tutor('e-1'));
    const copy = structuredClone(before);
    appendCaption(before, tutor('e-2'));
    expect(before).toEqual(copy);
    expect(EMPTY_TRANSCRIPT).toEqual([]);
  });
  it('keeps a caption that comes twice once, and gives back the same transcript', () => {
    const once = appendCaption(EMPTY_TRANSCRIPT, tutor('e-1', 'First.'));
    expect(appendCaption(once, tutor('e-1', 'Changed.'))).toBe(once); // the first one stands
    expect(appendCaption(once, learner('e-1')).length).toBe(2); // the same id from the other side is another line
  });
  it('keeps only the most recent entries, dropping the oldest', () => {
    let entries: readonly TranscriptEntry[] = EMPTY_TRANSCRIPT;
    for (let i = 0; i < MAX_TRANSCRIPT_ENTRIES + 3; i++) entries = appendCaption(entries, tutor(`e-${i}`));
    expect(entries.length).toBe(MAX_TRANSCRIPT_ENTRIES);
    expect(entries[0]?.id).toBe('e-3');
    expect(entries[entries.length - 1]?.id).toBe(`e-${MAX_TRANSCRIPT_ENTRIES + 2}`);
  });

  const caption = fc.record({
    type: fc.constant('caption' as const),
    speaker: fc.constantFrom('tutor' as const, 'learner' as const),
    id: fc.constantFrom('a', 'b', 'c', 'd', 'e', 'f'),
    text: fc.string({ minLength: 1, maxLength: 20 }),
    modality: fc.constantFrom('voice' as const, 'typed' as const),
  }).map((raw): CaptionMessage => ({ ...raw, modality: raw.speaker === 'tutor' ? null : raw.modality }));

  it('holds, for every run of captions: no line twice, the first of each kept, the order of arrival, within the bound', () => {
    fc.assert(
      fc.property(fc.array(caption, { maxLength: 80 }), (captions) => {
        const entries = captions.reduce(appendCaption, EMPTY_TRANSCRIPT);
        const keys = entries.map((entry) => `${entry.speaker}:${entry.id}`);
        expect(new Set(keys).size).toBe(keys.length);
        expect(entries.length).toBeLessThanOrEqual(MAX_TRANSCRIPT_ENTRIES);
        const firsts = new Map<string, CaptionMessage>();
        for (const c of captions) if (!firsts.has(`${c.speaker}:${c.id}`)) firsts.set(`${c.speaker}:${c.id}`, c);
        expect(keys).toEqual([...firsts.keys()]); // the order of first arrival (the bound is far from these runs)
        for (const entry of entries) expect(entry.text).toBe(firsts.get(`${entry.speaker}:${entry.id}`)?.text);
      }),
    );
  });
  it('is idempotent: adding what was just added changes nothing', () => {
    fc.assert(
      fc.property(fc.array(caption, { maxLength: 30 }), caption, (captions, one) => {
        const entries = captions.reduce(appendCaption, EMPTY_TRANSCRIPT);
        const once = appendCaption(entries, one);
        expect(appendCaption(once, one)).toBe(once);
      }),
    );
  });
});
