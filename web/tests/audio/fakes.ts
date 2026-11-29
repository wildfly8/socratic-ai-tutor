/** Stand-ins for the parts of Web Audio that the player, the microphone and the engine use. */

export class FakeBuffer {
  readonly data: Float32Array;
  constructor(readonly channels: number, readonly length: number, readonly sampleRate: number) {
    this.data = new Float32Array(length);
  }
  get duration(): number {
    return this.length / this.sampleRate;
  }
  getChannelData(_channel: number): Float32Array {
    return this.data;
  }
}

export class FakeSource {
  buffer: FakeBuffer | null = null;
  onended: ((event: Event) => unknown) | null = null;
  connectedTo: unknown[] = [];
  starts: number[] = [];
  stops = 0;
  disconnected = false;
  stopThrows = false;
  connect(destination: unknown): unknown {
    this.connectedTo.push(destination);
    return destination;
  }
  disconnect(): void {
    this.disconnected = true;
  }
  start(when = 0): void {
    this.starts.push(when);
  }
  stop(): void {
    this.stops += 1;
    if (this.stopThrows) throw new Error('InvalidStateError');
  }
  /** The browser says this source has finished playing. */
  end(): void {
    this.onended?.(new Event('ended'));
  }
}

export class FakeContext {
  currentTime = 0;
  state: 'running' | 'suspended' = 'running';
  readonly destination = { name: 'destination' };
  readonly sources: FakeSource[] = [];
  resumes = 0;
  readonly worklets: string[] = [];
  addModuleFails = false;
  readonly gains: Array<{ gain: { value: number }; connectedTo: unknown[]; disconnected: boolean; connect(d: unknown): unknown; disconnect(): void }> = [];
  readonly mediaSources: Array<{ stream: unknown; connectedTo: unknown[]; disconnected: boolean; connect(d: unknown): unknown; disconnect(): void }> = [];
  readonly audioWorklet = {
    addModule: async (url: string): Promise<void> => {
      this.worklets.push(url);
      if (this.addModuleFails) throw new Error('AbortError');
    },
  };
  createBuffer(channels: number, length: number, sampleRate: number): FakeBuffer {
    return new FakeBuffer(channels, length, sampleRate);
  }
  createBufferSource(): FakeSource {
    const source = new FakeSource();
    this.sources.push(source);
    return source;
  }
  createGain(): FakeContext['gains'][number] {
    const gain = { gain: { value: 1 }, connectedTo: [] as unknown[], disconnected: false, connect(d: unknown) { this.connectedTo.push(d); return d; }, disconnect() { this.disconnected = true; } };
    this.gains.push(gain);
    return gain;
  }
  createMediaStreamSource(stream: unknown): FakeContext['mediaSources'][number] {
    const source = { stream, connectedTo: [] as unknown[], disconnected: false, connect(d: unknown) { this.connectedTo.push(d); return d; }, disconnect() { this.disconnected = true; } };
    this.mediaSources.push(source);
    return source;
  }
  resume(): Promise<void> {
    this.resumes += 1;
    this.state = 'running';
    return Promise.resolve();
  }
}

export class FakeTrack {
  stopped = 0;
  onended: (() => void) | null = null;
  stop(): void {
    this.stopped += 1;
  }
}

export class FakeStream {
  readonly tracks = [new FakeTrack()];
  getAudioTracks(): FakeTrack[] {
    return this.tracks;
  }
  getTracks(): FakeTrack[] {
    return this.tracks;
  }
}

export class FakeWorkletNode {
  readonly port: { onmessage: ((event: { data: unknown }) => void) | null } = { onmessage: null };
  connectedTo: unknown[] = [];
  disconnected = false;
  constructor(readonly context: unknown, readonly name: string, readonly options: Record<string, unknown>) {}
  connect(destination: unknown): unknown {
    this.connectedTo.push(destination);
    return destination;
  }
  disconnect(): void {
    this.disconnected = true;
  }
  /** The worklet posts one frame of PCM16 bytes. */
  frame(bytes: Uint8Array): void {
    this.port.onmessage?.({ data: bytes.slice().buffer });
  }
}
