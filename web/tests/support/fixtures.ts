import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

/** The wire fixtures that the Python codecs generate (tests/integration/voice/web_protocol_fixtures.py). */
const path = fileURLToPath(new URL('../../../tests/fixtures/voice/web_protocol.json', import.meta.url));

export interface Recipe {
  template?: string;
  pad_char?: string;
  total_chars?: number;
  nest?: [string, string, number];
}
export interface FixtureFrame {
  name: string;
  text?: string;
  recipe?: Recipe;
  message?: { type: string; state?: string; reason?: string; speaker?: string; id?: string; text?: string; modality?: string | null };
  error?: string;
}
export interface Fixtures {
  constants: { sample_rate: number; frame_unit_bytes: number; max_audio_frame_bytes: number; max_frame_chars: number; max_token_chars: number; max_text_chars: number };
  gateway_to_tablet: { valid: FixtureFrame[]; invalid: FixtureFrame[] };
  tablet_to_gateway: Array<{
    name: string;
    kind: 'hello' | 'talk_button' | 'text' | 'stop';
    text: string;
    session_token?: string;
    connection_id?: string;
    down?: boolean;
    value?: string;
    pasted?: boolean;
  }>;
  tablet_hello_refusals: Array<{ name: string; session_token_chars: number; session_token_char: string; connection_id: string }>;
  tablet_text_refusals: Array<{ name: string; value: string; pasted: boolean }>;
  pcm16: {
    vectors: Array<{ name: string; samples: number[]; hex: string }>;
    float_to_int16: Array<{ float: number; int16: number }>;
  };
  audio_frames: { unit_bytes: number; max_bytes: number; verdicts: Array<{ bytes: number; accepted: boolean }> };
}

export const fixtures: Fixtures = JSON.parse(readFileSync(path, 'utf8')) as Fixtures;

/** The text of a fixture frame: given outright, a template padded to a length, or a nesting. */
export function textOf(frame: FixtureFrame): string {
  if (frame.text !== undefined) return frame.text;
  const recipe = frame.recipe;
  if (recipe === undefined) throw new Error('a fixture frame has text or a recipe');
  if (recipe.nest !== undefined) {
    const [opening, closing, depth] = recipe.nest;
    return opening.repeat(depth) + closing.repeat(depth);
  }
  const template = recipe.template ?? '';
  const padding = (recipe.total_chars ?? 0) - template.replace('{PAD}', '').length;
  return template.replace('{PAD}', (recipe.pad_char ?? 'x').repeat(padding));
}

export function hexToBytes(hex: string): Uint8Array {
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  return out;
}

export function bytesToHex(bytes: Uint8Array): string {
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}
