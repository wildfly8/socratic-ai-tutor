import { useEffect, useRef } from 'react';
import type { Catalog } from '../i18n/messages';
import type { TranscriptEntry } from '../screen/transcript';

/**
 * The running transcript (FR-VOX-14, VOX-D24): a live region, so that a screen reader announces each line as it is added and
 * the page follows the conversation. The region is there before the first line, which is what makes the first one heard.
 * The words are the gateway's captions, shown as text and never as markup.
 */
export function Transcript({ entries, catalog }: { entries: readonly TranscriptEntry[]; catalog: Catalog }) {
  const region = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const node = region.current;
    if (node !== null && typeof node.scrollTo === 'function') node.scrollTo({ top: node.scrollHeight });
  }, [entries]);
  return (
    <div ref={region} id="transcript" className="transcript" role="log" aria-label={catalog.transcript} aria-live="polite" aria-relevant="additions" data-testid="transcript" tabIndex={0}>
      {entries.length === 0 ? (
        <p className="transcript-empty" data-testid="transcript-empty">{catalog.transcriptEmpty}</p>
      ) : (
        <ol>
          {entries.map((entry) => (
            <li key={`${entry.speaker}:${entry.id}`} className="turn" data-speaker={entry.speaker} data-modality={entry.modality ?? ''}>
              <span className="who">{entry.speaker === 'tutor' ? catalog.speakerTutor : catalog.speakerLearner}</span>
              {entry.modality === 'typed' ? <span className="how">{catalog.viaTyped}</span> : null}
              <span className="said">{entry.text}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
