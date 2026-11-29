/**
 * A streaming resampler: the AudioWorklet gets the microphone's blocks at the audio context's own rate (48 000 or
 * 44 100 Hz on most tablets) and the gateway wants 16 kHz. A Kaiser-windowed sinc low-pass filter (cut-off at the output's
 * Nyquist frequency, about 1.8 ms long whatever the input rate: speech up to 7 kHz passes, nothing above 9 kHz folds back
 * in at better than 60 dB) is evaluated at each output instant from a fine table of its impulse response, and normalised
 * by its own weights so that a constant stays constant. The result does not depend on how the input is cut into blocks.
 */

const TABLE_RESOLUTION = 512; // table entries per input sample
const KAISER_BETA = 6;
const FILTER_SECONDS = 0.0009; // each side of the output instant

function bessel0(x: number): number {
  let sum = 1;
  let term = 1;
  for (let k = 1; k < 40; k++) {
    term *= (x / (2 * k)) ** 2;
    sum += term;
    if (term < 1e-12 * sum) break;
  }
  return sum;
}

const sinc = (x: number): number => (x === 0 ? 1 : Math.sin(Math.PI * x) / (Math.PI * x));

export class StreamResampler {
  readonly #step: number; // input samples per output sample
  readonly #half: number; // input samples each side of the output instant that the filter reads
  readonly #table: Float64Array;
  readonly #passthrough: boolean;
  #buffer: Float32Array;
  #position: number;

  constructor(inputRate: number, outputRate: number) {
    for (const rate of [inputRate, outputRate]) {
      if (!(typeof rate === 'number' && Number.isFinite(rate) && rate > 0)) throw new RangeError('a sample rate is a positive finite number');
    }
    this.#passthrough = inputRate === outputRate;
    this.#step = inputRate / outputRate;
    this.#half = Math.max(8, Math.ceil(FILTER_SECONDS * inputRate));
    const cutoff = Math.min(1, outputRate / inputRate); // relative to the input's Nyquist frequency
    const half = this.#half;
    const size = 2 * half * TABLE_RESOLUTION + 2;
    this.#table = new Float64Array(size);
    const norm = bessel0(KAISER_BETA);
    for (let i = 0; i < size; i++) {
      const d = i / TABLE_RESOLUTION - half; // distance from the output instant, in input samples
      const x = d / half;
      const window = Math.abs(x) >= 1 ? 0 : bessel0(KAISER_BETA * Math.sqrt(1 - x * x)) / norm;
      this.#table[i] = cutoff * sinc(cutoff * d) * window;
    }
    this.#buffer = new Float32Array(half); // silence before the start, so that the first outputs are defined
    this.#position = half;
  }

  process(input: Float32Array): Float32Array {
    if (this.#passthrough) return input.slice();
    const half = this.#half;
    const total = new Float32Array(this.#buffer.length + input.length);
    total.set(this.#buffer, 0);
    total.set(input, this.#buffer.length);
    const out: number[] = [];
    let position = this.#position;
    while (position + half < total.length) {
      const n = Math.floor(position);
      const fraction = position - n;
      let accumulated = 0;
      let weights = 0;
      for (let k = -half + 1; k <= half; k++) {
        const x = (fraction - k + half) * TABLE_RESOLUTION;
        const i = Math.floor(x);
        const t = x - i;
        const w = (this.#table[i] as number) * (1 - t) + (this.#table[i + 1] as number) * t;
        accumulated += (total[n + k] as number) * w;
        weights += w;
      }
      out.push(weights === 0 ? 0 : accumulated / weights);
      position += this.#step;
    }
    const keepFrom = Math.max(0, Math.floor(position) - half + 1);
    this.#buffer = total.slice(keepFrom);
    this.#position = position - keepFrom;
    return Float32Array.from(out);
  }

  reset(): void {
    this.#buffer = new Float32Array(this.#half);
    this.#position = this.#half;
  }
}
