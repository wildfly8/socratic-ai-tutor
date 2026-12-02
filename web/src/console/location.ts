/** The address's fragment as a port: the console reads which class it shows from it and says where it goes through it. A test gives it a fake. */

export interface LocationPort {
  getHash(): string;
  setHash(hash: string): void;
  subscribe(listener: () => void): () => void;
}

export function browserLocation(win: { location: { hash: string }; addEventListener(type: 'hashchange', listener: () => void): void; removeEventListener(type: 'hashchange', listener: () => void): void }): LocationPort {
  return {
    getHash: () => win.location.hash,
    setHash: (hash) => {
      win.location.hash = hash;
    },
    subscribe: (listener) => {
      win.addEventListener('hashchange', listener);
      return () => win.removeEventListener('hashchange', listener);
    },
  };
}

const CLASS = /^#\/classes\/([A-Za-z0-9_.:-]{1,100})$/;

/** The class an address names, or null for the chooser. */
export function classOfHash(hash: string): string | null {
  const found = CLASS.exec(hash);
  return found === null ? null : (found[1] ?? null);
}

export const hashOfClass = (id: string): string => `#/classes/${id}`;
