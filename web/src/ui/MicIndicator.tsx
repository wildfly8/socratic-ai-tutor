import { useEffect, useRef } from 'react';
import type { Catalog } from '../i18n/messages';
import { MicIcon } from './icons';

/**
 * The microphone indicator: lit exactly while the microphone is open (the screen's `micOpen`, which is true only in the
 * live phases), with a ring that grows with the level of what the tablet hears. Closed, it shows the microphone crossed out.
 * The level reaches the ring through a CSS variable written straight to the element, not through React, so that fifty
 * frames a second never re-render the screen.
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
  const element = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const node = element.current;
    node?.style.setProperty('--level', '0');
    if (!open) return undefined;
    return subscribeLevel((level) => node?.style.setProperty('--level', level.toFixed(2)));
  }, [open, subscribeLevel]);
  return (
    <div ref={element} className="mic" data-open={open} data-testid="mic-indicator" role="img" aria-label={open ? catalog.micOn : catalog.micOff}>
      <MicIcon slashed={!open} />
    </div>
  );
}
