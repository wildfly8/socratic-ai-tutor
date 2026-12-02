import { createContext, useContext } from 'react';
import type { CommandRequest, Room, View } from '../api/types';
import type { Catalog, Locale } from '../i18n/messages';
import type { ConsoleState } from '../logic/state';

/** What every part of a class's screen is given: the words, the view, the state, the time, and the one way to give a command. */
export interface ClassContext {
  t: Catalog;
  locale: Locale;
  view: View;
  state: ConsoleState;
  now: number; // ms: the on-screen clocks run from it
  send: (request: CommandRequest) => Promise<boolean>; // true when the server accepted it
  busy: (request: CommandRequest) => boolean; // the same command is on its way
  roomName: (room: Room | string) => string;
}

export const ClassCtx = createContext<ClassContext | null>(null);

export function useClass(): ClassContext {
  const value = useContext(ClassCtx);
  if (value === null) throw new Error('a part of the class screen was drawn outside it');
  return value;
}
