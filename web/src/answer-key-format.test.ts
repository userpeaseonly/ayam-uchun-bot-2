import { describe, expect, it } from 'vitest';
import { alternatives, msKeyRows, splitAlternatives } from './answer-key-format';

describe('paper answer-key formats', () => {
  it('creates the mixed national exam preset including matching choices', () => {
    const rows = msKeyRows();
    expect(rows).toHaveLength(44);
    expect(rows.slice(0, 32).every(row => row.kind === 'choice' && row.optionCount === 4)).toBe(true);
    expect(rows.slice(32, 35).every(row => row.kind === 'choice' && row.optionCount === 6)).toBe(true);
    expect(rows.slice(35, 39).every(row => row.kind === 'open')).toBe(true);
    expect(rows.slice(39).every(row => row.kind === 'parts')).toBe(true);
  });
  it('splits separators only when explicitly selected and retains literal punctuation otherwise', () => {
    expect(alternatives('1/2\nega, kesim')).toEqual(['1/2', 'ega, kesim']);
    expect(splitAlternatives('ichra / da', 'slash')).toEqual(['ichra', 'da']);
    expect(splitAlternatives('va, hamda', 'comma')).toEqual(['va', 'hamda']);
    expect(splitAlternatives('1/2\nega, kesim', 'newline')).toEqual(['1/2', 'ega, kesim']);
  });
});
