/**
 * Where the portal is, as the address's fragment says (`#/children/<id>/consent`). A fragment never reaches a server, so a child's id is
 * in no server's log, and the back button and a reload work without the server knowing any page but the one. Parsing is total: an
 * address that is not one of ours is the home screen.
 */

export const SECTIONS = ['consent', 'limit', 'safety', 'progress', 'deletion'] as const;
export type Section = (typeof SECTIONS)[number];

export type Route =
  | { name: 'home' }
  | { name: 'notice' }
  | { name: 'newChild' }
  | { name: 'child'; id: string }
  | { name: 'section'; id: string; section: Section };

const ID = /^[A-Za-z0-9_.:-]{1,100}$/; // the server's own rule for an id (`shared.ids.is_valid_id`)

export const isId = (value: string): boolean => ID.test(value);

const isSection = (value: string | undefined): value is Section => SECTIONS.some((section) => section === value);

export const HOME: Route = { name: 'home' };

export function parseRoute(hash: string): Route {
  const path = hash.startsWith('#') ? hash.slice(1) : hash;
  const parts = path.split('/').filter((part) => part !== '');
  const [first, second, third, ...rest] = parts;
  if (rest.length > 0) return HOME;
  if (first === undefined) return HOME;
  if (first === 'notice') return second === undefined ? { name: 'notice' } : HOME;
  if (first !== 'children' || second === undefined) return HOME;
  if (second === 'new') return third === undefined ? { name: 'newChild' } : HOME;
  if (!isId(second)) return HOME;
  if (third === undefined) return { name: 'child', id: second };
  return isSection(third) ? { name: 'section', id: second, section: third } : HOME;
}

export function formatRoute(route: Route): string {
  switch (route.name) {
    case 'home':
      return '#/';
    case 'notice':
      return '#/notice';
    case 'newChild':
      return '#/children/new';
    case 'child':
      return `#/children/${route.id}`;
    case 'section':
      return `#/children/${route.id}/${route.section}`;
  }
}

/** The id of the child that a route is about, if it is about one. */
export function childOf(route: Route): string | null {
  return route.name === 'child' || route.name === 'section' ? route.id : null;
}
