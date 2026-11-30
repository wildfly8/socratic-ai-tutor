/** The address's fragment as a port: the portal reads where it is from it and says where it goes through it. A test gives it a fake. */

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
