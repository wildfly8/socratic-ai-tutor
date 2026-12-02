/**
 * A server-sent-events reader that takes the stream's text in whatever pieces it arrives and gives back what is whole: a `data` frame
 * (its lines joined by a newline) or a comment (the keepalive). The fields `event`, `id` and `retry` are not used by this API and are
 * ignored. A frame that has no `data` line is nothing. Lines end with LF, CR or CRLF.
 */

export type SseItem = { kind: 'data'; data: string } | { kind: 'comment' };

const MAX_PENDING = 64 * 1024; // a frame is a view: a stream that never ends a line is not this server's

export class SseParser {
  private buffer = '';
  private data: string[] = [];
  private skipLf = false;

  push(chunk: string): SseItem[] {
    const out: SseItem[] = [];
    let text = this.buffer + chunk;
    if (this.skipLf && text.startsWith('\n')) text = text.slice(1);
    this.skipLf = false;
    let start = 0;
    for (let i = 0; i < text.length; i += 1) {
      const c = text[i];
      if (c !== '\n' && c !== '\r') continue;
      if (c === '\r' && i === text.length - 1) {
        this.skipLf = true; // a CR at the end of a chunk may be the first half of CRLF
      }
      this.line(text.slice(start, i), out);
      if (c === '\r' && text[i + 1] === '\n') i += 1;
      start = i + 1;
    }
    this.buffer = text.slice(start);
    if (this.buffer.length > MAX_PENDING) throw new Error('stream-frame-too-long');
    return out;
  }

  private line(line: string, out: SseItem[]): void {
    if (line === '') {
      if (this.data.length > 0) out.push({ kind: 'data', data: this.data.join('\n') });
      this.data = [];
      return;
    }
    if (line.startsWith(':')) {
      out.push({ kind: 'comment' });
      return;
    }
    const colon = line.indexOf(':');
    const name = colon === -1 ? line : line.slice(0, colon);
    if (name !== 'data') return;
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    this.data.push(value);
  }
}
