/**
 * The AudioWorklet that runs on the audio rendering thread: the microphone's blocks (128 mono samples at the context's
 * own rate) go through `CaptureChain` and the frames it completes are posted to the page as transferred buffers. Nothing
 * here knows the page; the page's policy loads this file as its own script. The worklet scope's globals are read through
 * `globalThis` so that no ambient declaration leaks into the rest of the program.
 */

import { CAPTURE_FRAME_MS, CAPTURE_PROCESSOR } from './constants';
import { CaptureChain } from './capture';

interface WorkletScope {
  readonly sampleRate: number;
  registerProcessor(name: string, processor: new (...args: never[]) => unknown): void;
  readonly AudioWorkletProcessor: new (options?: unknown) => { readonly port: MessagePort };
}

const scope = globalThis as unknown as WorkletScope;

class ArkCaptureProcessor extends scope.AudioWorkletProcessor {
  readonly #chain: CaptureChain;

  constructor(options?: { processorOptions?: { frameMs?: number } }) {
    super(options);
    this.#chain = new CaptureChain(scope.sampleRate, options?.processorOptions?.frameMs ?? CAPTURE_FRAME_MS);
  }

  process(inputs: Float32Array[][]): boolean {
    const channel = inputs[0]?.[0];
    if (channel !== undefined && channel.length > 0) {
      for (const frame of this.#chain.push(channel)) this.port.postMessage(frame.buffer, [frame.buffer as ArrayBuffer]);
    }
    return true; // keep running until the page disconnects the node
  }
}

scope.registerProcessor(CAPTURE_PROCESSOR, ArkCaptureProcessor);
