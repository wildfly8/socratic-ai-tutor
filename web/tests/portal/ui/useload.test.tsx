// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useLoad } from '../../../src/portal/ui/useLoad';

afterEach(cleanup);

/** A promise that the test settles by hand, so that the order of answers is the test's. */
function later<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

function Probe({ load, keyed, onError }: { load: () => Promise<string>; keyed: string; onError: (error: unknown) => void }) {
  const { state, reload } = useLoad(load, [keyed], onError);
  return (
    <div>
      <span data-testid="status">{state.status}</span>
      <span data-testid="data">{state.status === 'ready' ? state.data : ''}</span>
      <span data-testid="error">{state.status === 'failed' ? String(state.error) : ''}</span>
      <button type="button" onClick={reload} data-testid="reload" />
    </div>
  );
}
const status = (): string | null => screen.getByTestId('status').textContent;
const data = (): string | null => screen.getByTestId('data').textContent;

describe('loading what a screen shows', () => {
  it('is loading, and then ready with the answer', async () => {
    const answer = later<string>();
    render(<Probe load={() => answer.promise} keyed="a" onError={() => undefined} />);
    expect(status()).toBe('loading');
    await act(async () => answer.resolve('first'));
    expect(status()).toBe('ready');
    expect(data()).toBe('first');
  });
  it('is failed with the error, which it also hands to the portal', async () => {
    const answer = later<string>();
    const onError = vi.fn();
    render(<Probe load={() => answer.promise} keyed="a" onError={onError} />);
    await act(async () => answer.reject(new Error('refused')));
    expect(status()).toBe('failed');
    expect(screen.getByTestId('error').textContent).toBe('Error: refused');
    expect(onError).toHaveBeenCalledTimes(1);
    expect(String(onError.mock.calls[0]?.[0])).toBe('Error: refused');
  });
  it('starts again from loading when what it loads is another thing, and drops the answer of the thing before', async () => {
    const first = later<string>();
    const second = later<string>();
    const answers = new Map([['a', first], ['b', second]]);
    const { rerender } = render(<Probe load={() => answers.get('a')!.promise} keyed="a" onError={() => undefined} />);
    rerender(<Probe load={() => answers.get('b')!.promise} keyed="b" onError={() => undefined} />);
    expect(status()).toBe('loading');
    await act(async () => first.resolve('stale')); // the screen moved on: this is not for it
    expect(status()).toBe('loading');
    await act(async () => second.resolve('current'));
    expect(data()).toBe('current');
  });
  it('never shows what was loaded for one thing as the answer for another, not even for the render in which they change', async () => {
    const seen: string[] = [];
    const first = later<string>();
    const second = later<string>();
    function Recorder({ keyed, load }: { keyed: string; load: () => Promise<string> }) {
      const { state } = useLoad(load, [keyed], () => undefined);
      seen.push(`${keyed}:${state.status === 'ready' ? state.data : state.status}`);
      return null;
    }
    const { rerender } = render(<Recorder keyed="a" load={() => first.promise} />);
    await act(async () => first.resolve('answer-a'));
    rerender(<Recorder keyed="b" load={() => second.promise} />);
    await act(async () => second.resolve('answer-b'));
    expect(seen).toContain('a:answer-a');
    expect(seen).toContain('b:answer-b');
    expect(seen).not.toContain('b:answer-a'); // the render in which the key changed shows loading, not the old answer
    expect(seen.filter((entry) => entry.startsWith('b:'))[0]).toBe('b:loading');
  });
  it('does not hand the portal an error that belongs to a screen that has gone', async () => {
    const first = later<string>();
    const second = later<string>();
    const onError = vi.fn();
    const { rerender } = render(<Probe load={() => first.promise} keyed="a" onError={onError} />);
    rerender(<Probe load={() => second.promise} keyed="b" onError={onError} />);
    await act(async () => first.reject(new Error('old')));
    expect(onError).not.toHaveBeenCalled();
  });
  it('reads again on request without going blank, and shows the new answer when it comes', async () => {
    let count = 0;
    const answers = [later<string>(), later<string>()];
    render(<Probe load={() => answers[count++]!.promise} keyed="a" onError={() => undefined} />);
    await act(async () => answers[0]!.resolve('one'));
    fireEvent.click(screen.getByTestId('reload'));
    expect(status()).toBe('ready'); // still showing the first
    expect(data()).toBe('one');
    await act(async () => answers[1]!.resolve('two'));
    expect(data()).toBe('two');
    expect(count).toBe(2);
  });
  it('keeps the newest answer when two reads cross', async () => {
    let count = 0;
    const answers = [later<string>(), later<string>(), later<string>()];
    render(<Probe load={() => answers[count++]!.promise} keyed="a" onError={() => undefined} />);
    await act(async () => answers[0]!.resolve('zero'));
    fireEvent.click(screen.getByTestId('reload'));
    fireEvent.click(screen.getByTestId('reload'));
    await act(async () => answers[2]!.resolve('newest'));
    await act(async () => answers[1]!.resolve('older')); // arrives last, and is not the newest
    expect(data()).toBe('newest');
  });
  it('shows a failed read after a good one as failed, and tells the portal', async () => {
    let count = 0;
    const answers = [later<string>(), later<string>()];
    const onError = vi.fn();
    render(<Probe load={() => answers[count++]!.promise} keyed="a" onError={onError} />);
    await act(async () => answers[0]!.resolve('one'));
    fireEvent.click(screen.getByTestId('reload'));
    await act(async () => answers[1]!.reject(new Error('gone')));
    expect(status()).toBe('failed');
    expect(onError).toHaveBeenCalledTimes(1);
  });
  it('drops an answer that comes after the screen is gone, and says nothing about it', async () => {
    const answer = later<string>();
    const onError = vi.fn();
    const { unmount } = render(<Probe load={() => answer.promise} keyed="a" onError={onError} />);
    unmount();
    await act(async () => answer.reject(new Error('late')));
    expect(onError).not.toHaveBeenCalled();
  });
  it('uses the newest loader and the newest error handler when it reads again', async () => {
    const first = later<string>();
    const second = later<string>();
    const { rerender } = render(<Probe load={() => first.promise} keyed="a" onError={() => undefined} />);
    await act(async () => first.resolve('one'));
    const onError = vi.fn();
    rerender(<Probe load={() => second.promise} keyed="a" onError={onError} />);
    fireEvent.click(screen.getByTestId('reload'));
    await act(async () => second.reject(new Error('x')));
    expect(onError).toHaveBeenCalledTimes(1);
  });
});
