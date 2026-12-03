import { describe, expect, it } from 'vitest';
import { applyDocumentKeys, documentKeySlots, parseQuickKeys } from './quick-keys';
import type { Question, TestDocument } from './types';

function fixture(): TestDocument {
  const q = (number: number, patch: Partial<Question> = {}): Question => ({ number, kind: 'choice', text: 'Savol',
    options: 'ABCD'.split('').map(label => ({ label, text: label })), answer: 'B', rubric: '', accepted_answers: [], parts: [],
    passage_id: null, source_pages: [], media: [], points: 2.5, reviewed: false, warnings: [], ...patch });
  return { version: 1, title: 'Test', passages: [], warnings: [], questions: [q(1), q(2, { kind: 'matching', options: 'ABCDEF'.split('').map(label => ({ label, text: label })) }),
    q(3, { kind: 'open', options: [], accepted_answers: ['old'], rubric: 'Mezon saqlansin.' }),
    q(4, { kind: 'open', options: [], parts: [{ id: 'a', prompt: 'Birinchi', accepted_answers: ['old a'] }, { id: 'b', prompt: 'Ikkinchi', accepted_answers: ['old b'], rubric: 'b mezoni' }] }), q(5)] };
}

describe('teacher quick answer keys', () => {
  it('maps unnumbered lines across choices, matching, open and a/b slots', () => {
    const document = fixture();
    const edits = parseQuickKeys('a\r\nf\r\nega, kesim\r\nsuv\r\nhavo\r\nc\r\n', documentKeySlots(document.questions));
    expect(edits).toEqual([{ number: 1, value: 'A' }, { number: 2, value: 'F' }, { number: 3, value: 'ega, kesim' },
      { number: 4, part: 'a', value: 'suv' }, { number: 4, part: 'b', value: 'havo' }, { number: 5, value: 'C' }]);
    const result = applyDocumentKeys(document, edits);
    expect(result.questions[2].accepted_answers).toEqual(['ega, kesim']);
    expect(result.questions[2].rubric).toBe('Mezon saqlansin.');
    expect(result.questions[3].parts[1]).toEqual({ id: 'b', prompt: 'Ikkinchi', accepted_answers: ['havo'], rubric: 'b mezoni' });
    expect(document.questions[3].parts[1].accepted_answers).toEqual(['old b']);
  });

  it.each(['ad', 'a d', 'a,d', 'a; d'])('accepts compact choices: %s', text => {
    expect(parseQuickKeys(text, documentKeySlots(fixture().questions))).toEqual([{ number: 1, value: 'A' }, { number: 2, value: 'D' }]);
  });

  it('keeps blank rows in position and supports starting at a chosen part', () => {
    const slots = documentKeySlots(fixture().questions);
    const edits = parseQuickKeys('A\n\nega\nsuv\nhavo\nB', slots);
    expect(edits.some(e => e.number === 2)).toBe(false);
    expect(edits.find(e => e.number === 3)?.value).toBe('ega');
    expect(parseQuickKeys('suv\nhavo', slots, 3)).toEqual([{ number: 4, part: 'a', value: 'suv' }, { number: 4, part: 'b', value: 'havo' }]);
  });

  it('does not split short open answers or interpret numeric expressions as question numbers', () => {
    const slots = documentKeySlots(fixture().questions);
    for (const text of ['bad', 'A B', '1:2', '1.5', 'ega, kesim']) expect(parseQuickKeys(text, slots, 2)).toEqual([{ number: 3, value: text }]);
  });

  it('retains the old numbered format and allows explicit open and part keys', () => {
    const slots = documentKeySlots(fixture().questions);
    expect(parseQuickKeys('1:a, 2:f', slots)).toEqual([{ number: 1, value: 'A' }, { number: 2, value: 'F' }]);
    expect(parseQuickKeys('3: ega, kesim\n4a:suv\n4b:havo', slots)).toEqual([{ number: 3, value: 'ega, kesim' }, { number: 4, part: 'a', value: 'suv' }, { number: 4, part: 'b', value: 'havo' }]);
  });

  it.each(['F', 'A\nB\nega\nsuv\nhavo\nC\nA', '1:A, 1:B', '99:A', '4:suv', '1:A garbage'])('rejects ambiguous or invalid lists without changing the original: %s', text => {
    const document = fixture(); const before = JSON.stringify(document);
    expect(() => parseQuickKeys(text, documentKeySlots(document.questions))).toThrow();
    expect(JSON.stringify(document)).toBe(before);
  });

  it('validates an entire patch before changing a key and preserves untouched variants', () => {
    const document = fixture(); const before = JSON.stringify(document);
    expect(() => applyDocumentKeys(document, [{ number: 1, value: 'A' }, { number: 2, value: 'Z' }])).toThrow();
    expect(JSON.stringify(document)).toBe(before);
    const updated = applyDocumentKeys(document, [{ number: 4, part: 'a', value: 'suv\nwater' }]);
    expect(updated.questions[3].parts[0].accepted_answers).toEqual(['suv', 'water']);
    expect(updated.questions[3].parts[1]).toEqual(document.questions[3].parts[1]);
    expect(updated.questions[0]).toBe(document.questions[0]);
  });
});
