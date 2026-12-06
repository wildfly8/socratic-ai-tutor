/**
 * Where the portal is, as the address's fragment says (`#/learners/<id>/consent`, `#/me/progress`). A fragment never reaches a server,
 * so a learner's id is in no server's log, and the back button and a reload work without the server knowing any page but the one.
 * Parsing is total: an address that is not one of ours is the home screen.
 *
 * The screens of the account holder exist for two subjects (specs/004-family FAM-D38): one of a guardian's learners (`#/learners/...`)
 * and the signed-in learner's own account (`#/me/...`), so a section's route carries the subject it is about.
 */

import type { Subject } from '../api/types';

export const SECTIONS = ['consent', 'limit', 'safety', 'progress', 'deletion'] as const;
export type Section = (typeof SECTIONS)[number];

export type Route =
  | { name: 'home' }
  | { name: 'notice' }
  | { name: 'newLearner' }
  | { name: 'learner'; id: string }
  | { name: 'me' }
  | { name: 'section'; subject: Subject; section: Section };

const ID = /^[A-Za-z0-9_.:-]{1,100}$/; // the server's own rule for an id (`shared.ids.is_valid_id`)

export const isId = (value: string): boolean => ID.test(value);

const isSection = (value: string | undefined): value is Section => SECTIONS.some((section) => section === value);

export const HOME: Route = { name: 'home' };

export function parseRoute(hash: string): Route {
  const path = hash.startsWith('#') ? hash.slice(1) : hash;
  const parts = path.split('/').filter((part) => part !== '');
  const [first, second, third, ...rest] = parts;
  if (rest.length > 0 || first === undefined) return HOME;
  if (first === 'notice') return second === undefined ? { name: 'notice' } : HOME;
  if (first === 'me') {
    if (second === undefined) return { name: 'me' };
    return third === undefined && isSection(second) ? { name: 'section', subject: { kind: 'self' }, section: second } : HOME;
  }
  if (first !== 'learners' || second === undefined) return HOME;
  if (second === 'new') return third === undefined ? { name: 'newLearner' } : HOME;
  if (!isId(second)) return HOME;
  if (third === undefined) return { name: 'learner', id: second };
  return isSection(third) ? { name: 'section', subject: { kind: 'learner', id: second }, section: third } : HOME;
}

export function formatRoute(route: Route): string {
  switch (route.name) {
    case 'home':
      return '#/';
    case 'notice':
      return '#/notice';
    case 'newLearner':
      return '#/learners/new';
    case 'learner':
      return `#/learners/${route.id}`;
    case 'me':
      return '#/me';
    case 'section':
      return route.subject.kind === 'self' ? `#/me/${route.section}` : `#/learners/${route.subject.id}/${route.section}`;
  }
}

/** The page of the account that a subject's sections hang from: where "back" goes. */
export const pageOf = (subject: Subject): Route => (subject.kind === 'self' ? { name: 'me' } : { name: 'learner', id: subject.id });
