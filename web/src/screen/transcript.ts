/**
 * The running transcript of the conversation (FR-VOX-14, VOX-D24): the tutor's committed text and the learner's own words,
 * in the order the gateway sent them, on the learner's own screen. It lives in the page's memory and nowhere else: nothing
 * is stored, exported or sent (VOX-D18), and the page's own bound keeps it small: only the most recent entries are held.
 * A caption that the gateway sends twice is kept once.
 */

import type { CaptionMessage, Modality, Speaker } from '../protocol/messages';

/** The most that is kept: a long lesson does not grow the page without end. */
export const MAX_TRANSCRIPT_ENTRIES = 200;

export interface TranscriptEntry {
  readonly speaker: Speaker;
  readonly id: string;
  readonly text: string;
  /** How a learner's words were made; null for the tutor's. */
  readonly modality: Modality | null;
}

export const EMPTY_TRANSCRIPT: readonly TranscriptEntry[] = [];

/** The transcript with one caption added at the end. The same array comes back when the caption is already in it. */
export function appendCaption(entries: readonly TranscriptEntry[], caption: CaptionMessage): readonly TranscriptEntry[] {
  if (entries.some((entry) => entry.speaker === caption.speaker && entry.id === caption.id)) return entries;
  const added: TranscriptEntry = { speaker: caption.speaker, id: caption.id, text: caption.text, modality: caption.modality };
  const next = [...entries, added];
  return next.length > MAX_TRANSCRIPT_ENTRIES ? next.slice(next.length - MAX_TRANSCRIPT_ENTRIES) : next;
}
