import { describe, expect, it } from 'vitest';
import { gatewayUrl } from '../../src/protocol/url';

describe('gatewayUrl: the only address the screen ever connects to is its own origin’s /voice', () => {
  it('uses wss for https and ws for http, on the page’s own host and port', () => {
    expect(gatewayUrl({ protocol: 'https:', host: 'tutor.example.test' })).toBe('wss://tutor.example.test/voice');
    expect(gatewayUrl({ protocol: 'http:', host: '127.0.0.1:8000' })).toBe('ws://127.0.0.1:8000/voice');
  });
  it('has no address for a page that is not served over http or https', () => {
    for (const protocol of ['file:', 'blob:', 'data:', 'about:', 'ftp:', '', 'ws:']) {
      expect(gatewayUrl({ protocol, host: 'x' })).toBeNull();
    }
  });
  it('has no address for a host that is not a plain host and port', () => {
    for (const host of ['', 'a b', 'user@evil.test', 'evil.test/voice#', 'evil.test?x=1', 'a\\b', 'a:b:c', 'evil.test:99999']) {
      expect(gatewayUrl({ protocol: 'https:', host })).toBeNull();
    }
  });
  it('accepts an IPv6 literal with a port', () => {
    expect(gatewayUrl({ protocol: 'http:', host: '[::1]:8000' })).toBe('ws://[::1]:8000/voice');
  });
});
