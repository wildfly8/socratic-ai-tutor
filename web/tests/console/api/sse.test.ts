import { describe, expect, it } from 'vitest';
import { SseParser } from '../../../src/console/api/sse';

const all = (...chunks: string[]) => {
  const parser = new SseParser();
  return chunks.flatMap((c) => parser.push(c));
};

describe('the server-sent-events reader', () => {
  it('gives a data frame when its blank line has come, and not before', () => {
    const p = new SseParser();
    expect(p.push('data: {"a":1}\n')).toEqual([]);
    expect(p.push('\n')).toEqual([{ kind: 'data', data: '{"a":1}' }]);
  });
  it('takes the stream in any pieces, even inside a word', () => {
    expect(all('da', 'ta: {"a"', ':1}\n', '\n')).toEqual([{ kind: 'data', data: '{"a":1}' }]);
  });
  it('tells a comment, which is the keepalive', () => {
    expect(all(': keepalive\n\n')).toEqual([{ kind: 'comment' }]);
  });
  it('joins the lines of one frame with a newline', () => {
    expect(all('data: a\ndata: b\n\n')).toEqual([{ kind: 'data', data: 'a\nb' }]);
  });
  it('removes one space after the colon and no more', () => {
    expect(all('data:  x\n\n')).toEqual([{ kind: 'data', data: ' x' }]);
    expect(all('data:x\n\n')).toEqual([{ kind: 'data', data: 'x' }]);
  });
  it('reads CRLF and CR line ends, even when the pair is split between pieces', () => {
    expect(all('data: a\r\n\r\n')).toEqual([{ kind: 'data', data: 'a' }]);
    expect(all('data: a\r\r')).toEqual([{ kind: 'data', data: 'a' }]);
    expect(all('data: a\r', '\n\r', '\n')).toEqual([{ kind: 'data', data: 'a' }]);
  });
  it('keeps the frames of CRLF streams apart', () => {
    expect(all('data: a\r\ndata: b\r\n\r\n')).toEqual([{ kind: 'data', data: 'a\nb' }]);
    expect(all('data: a\r\n\r\ndata: b\r\n\r\n')).toEqual([{ kind: 'data', data: 'a' }, { kind: 'data', data: 'b' }]);
  });
  it('ignores the fields it does not use, and a frame with no data is nothing', () => {
    expect(all('event: x\nid: 7\nretry: 5\n\n')).toEqual([]);
    expect(all('event: x\ndata: y\n\n')).toEqual([{ kind: 'data', data: 'y' }]);
  });
  it('keeps frames apart', () => {
    expect(all('data: 1\n\ndata: 2\n\n')).toEqual([{ kind: 'data', data: '1' }, { kind: 'data', data: '2' }]);
  });
  it('refuses a line that never ends', () => {
    expect(() => new SseParser().push('d'.repeat(70_000))).toThrow();
  });
});
