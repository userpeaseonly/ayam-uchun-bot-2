import { expect, it } from 'vitest';
import { nextCompanionRotation, readCompanionRotation } from './study-companion-rotation';

it('visits every card once per round, even when random values keep repeating', () => {
  for (const value of [0, .2, .5, .99]) {
    let rotation = readCompanionRotation(null);
    let previous: number | null = null;
    for (let round = 0; round < 10; round++) {
      const seen = [];
      for (let step = 0; step < 3; step++) {
        rotation = nextCompanionRotation(rotation, () => value);
        expect(rotation.last).not.toBe(previous);
        seen.push(rotation.last);
        previous = rotation.last;
      }
      expect(seen.sort()).toEqual([0, 1, 2]);
    }
  }
});

it('continues the same round after reopening instead of choosing the same first card again', () => {
  let rotation = nextCompanionRotation(readCompanionRotation(null), () => 0);
  const seen = [rotation.last];
  for (let i = 0; i < 2; i++) {
    rotation = nextCompanionRotation(readCompanionRotation(JSON.stringify(rotation)), () => 0);
    seen.push(rotation.last);
  }
  expect(seen.sort()).toEqual([0, 1, 2]);
});

it('discards malformed stored rotations', () => {
  for (const value of ['broken', 'null', '{}', '{"remaining":[1,1],"last":0}', '{"remaining":[3],"last":0}', '{"remaining":[1],"last":1}', '{"remaining":[],"last":"0"}']) {
    expect(readCompanionRotation(value)).toEqual({ remaining: [], last: null });
  }
});
