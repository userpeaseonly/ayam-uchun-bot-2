import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createGreetingPlayer, greetingMessages, greetingStart, type GreetingFrame } from './greeting-player';

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

it('holds a readable message, erases it, then types a different one within ten seconds', () => {
  const frames: GreetingFrame[] = [];
  const messages = greetingMessages('Aziza', 10);
  const player = createGreetingPlayer(messages, 0, frame => frames.push(frame), () => 0);
  vi.advanceTimersByTime(4_999);
  expect(frames).toHaveLength(1);
  vi.advanceTimersByTime(1);
  expect(frames.at(-1)?.phase).toBe('erase');
  vi.advanceTimersByTime(3_000);
  expect(frames.some(frame => frame.phase === 'erase' && frame.text === '')).toBe(true);
  expect(frames.some(frame => frame.phase === 'type')).toBe(true);
  expect(frames.at(-1)).toEqual({ text: messages[1], index: 1, phase: 'hold' });
  player.destroy();
  expect(vi.getTimerCount()).toBe(0);
});

it('keeps a complete message still while paused or hidden, then resumes without catching up', () => {
  const frames: GreetingFrame[] = [];
  const player = createGreetingPlayer(['Salom, Aziza!', 'Mashq qilamizmi?'], 0, frame => frames.push(frame), () => 0);
  vi.advanceTimersByTime(5_024);
  player.configure({ paused: true, reduced: false });
  const paused = frames.at(-1);
  expect(paused?.text).toBe('Salom, Aziza!');
  expect(paused?.phase).toBe('hold');
  vi.advanceTimersByTime(60_000);
  expect(frames.at(-1)).toBe(paused);
  expect(vi.getTimerCount()).toBe(0);
  player.configure({ paused: false, reduced: false });
  const count = frames.length;
  vi.advanceTimersByTime(4_999);
  expect(frames).toHaveLength(count);
  player.destroy();
});

it('changes complete messages without typing animation for reduced motion', () => {
  const frames: GreetingFrame[] = [];
  const player = createGreetingPlayer(['Birinchi', 'Ikkinchi'], 0, frame => frames.push(frame), () => .99);
  player.configure({ paused: false, reduced: true });
  vi.advanceTimersByTime(7_000);
  expect(frames.at(-1)?.text).toBe('Ikkinchi');
  expect(frames.every(frame => frame.phase === 'hold')).toBe(true);
  player.destroy();
  const count = frames.length;
  vi.advanceTimersByTime(60_000);
  expect(frames).toHaveLength(count);
});

it('does not repeat messages until the other suggestions have had a turn', () => {
  const seen: number[] = [];
  const player = createGreetingPlayer(['A', 'B', 'C', 'D'], 0, frame => { if (frame.phase === 'hold') seen.push(frame.index); }, () => 0);
  vi.advanceTimersByTime(15_200);
  expect(seen).toEqual([0, 1, 2, 3]);
  player.destroy();
});

it('avoids opening on the previous message and keeps time-of-day greetings appropriate', () => {
  for (const random of [0, .5, .99]) expect(greetingStart(12, 4, () => random)).not.toBe(4);
  expect(greetingStart(12, 999, () => 0)).toBe(0);
  expect(greetingMessages('Aziza', 9)[0]).toContain('Xayrli tong, Aziza!');
  expect(greetingMessages('Aziza', 14)[0]).toContain('Xayrli kun');
  expect(greetingMessages('Aziza', 21)[0]).toContain('Xayrli kech');
});
