import { useEffect, useRef } from 'react';
import type { Catalog } from '../i18n/messages';
import { MicIcon } from './icons';

/**
 * The microphone indicator: lit exactly while the microphone is open (the screen's `micOpen`, which is true only in the
 * live phases), with a ring that grows with the level of what the client hears, and a text that says so. Closed, it shows
 * the microphone crossed out. The level reaches the ring through a CSS variable written straight to the element, not
 * through React, so that fifty frames a second never re-render the screen.
 */
export function MicIndicator({
  open,
  subscribeLevel,
  catalog,
}: {
  open: boolean;
  subscribeLevel: (listener: (level: number) => void) => () => void;
  catalog: Catalog;
}) {
  const ring = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const node = ring.current;
    node?.style.setProperty('--level', '0');
    if (!open) return undefined;
    return subscribeLevel((level) => node?.style.setProperty('--level', level.toFixed(2)));
  }, [open, subscribeLevel]);
  return (
    <p className="mic" data-open={open} data-testid="mic-indicator">
      <span ref={ring} className="mic-ring" data-testid="mic-ring">
        <MicIcon slashed={!open} />
      </span>
      <span className="mic-text">{open ? catalog.micOn : catalog.micOff}</span>
    </p>
  );
}
