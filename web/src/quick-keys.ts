import type { Question, TestDocument } from './types';

export type KeySlot = { id: string; number: number; part?: string; labels: string[]; value: string };
export type KeyEdit = { number: number; part?: string; value: string };
export const slotLabel = (slot: KeyEdit) => `${slot.number}${slot.part ? slot.part : ''}-savol`;

export function documentKeySlots(questions: Question[]): KeySlot[] {
  return [...questions].sort((a, b) => a.number - b.number).flatMap(q => q.parts.length
    ? q.parts.map(part => ({ id: `${q.number}:${part.id}`, number: q.number, part: part.id, labels: [], value: (part.accepted_answers || []).join('\n') }))
    : [{ id: String(q.number), number: q.number, labels: q.kind === 'open' ? [] : q.options.map(o => o.label), value: q.kind === 'open' ? q.accepted_answers.join('\n') : q.answer }]);
}

function validated(slot: KeySlot, value: string): KeyEdit {
  value = value.trim();
  if (value.length > 1000) throw new Error(`${slotLabel(slot)}: javob 1000 belgidan oshmasin.`);
  if (slot.labels.length) {
    value = value.toUpperCase();
    if (!slot.labels.includes(value)) throw new Error(`${slotLabel(slot)} uchun ${slot.labels.join(', ')} dan bittasini tanlang.`);
  }
  return { number: slot.number, ...(slot.part ? { part: slot.part } : {}), value };
}

export function parseQuickKeys(text: string, slots: KeySlot[], start = 0): KeyEdit[] {
  if (!text.trim()) return [];
  if (!slots[start]) throw new Error('Boshlanish savolini tanlang.');
  const edits: KeyEdit[] = [];
  const numbered = /^\s*\d{1,2}(?:\s*[a-z])?\s*[.:)\-]\s*/i.test(text)
    && (slots[start].labels.length > 0 || /^\s*\d{1,2}\s*[a-z]\s*[.:)]/i.test(text));
  if (numbered) {
    const seen = new Set<string>();
    const pattern = /(?:^|[\n,;])\s*(\d{1,2})(?:\s*([a-z]))?\s*[.:)\-]\s*([\s\S]*?)(?=(?:[\n,;]\s*\d{1,2}(?:\s*[a-z])?\s*[.:)\-])|$)/gi;
    const rest = text.replace(pattern, (_, n: string, p: string | undefined, value: string) => {
      const number = Number(n); const part = p?.toLowerCase();
      const slot = slots.find(s => s.number === number && s.part === part);
      if (!slot) throw new Error(`${number}${part || ''}-savol topilmadi. a/b qismlarini alohida kiriting.`);
      if (seen.has(slot.id)) throw new Error(`${slotLabel(slot)} takrorlangan.`);
      seen.add(slot.id);
      if (value.trim()) edits.push(validated(slot, value));
      return '';
    });
    if (rest.replace(/[\s,;]/g, '') || !edits.length) throw new Error('Kalitdagi barcha javoblarni tekshiring. Hech biri o‘zgartirilmadi.');
    return edits;
  }
  let lines = text.replace(/\r\n?/g, '\n').split('\n');
  while (lines.length && !lines.at(-1)?.trim()) lines.pop();
  if (lines.length === 1 && slots[start].labels.length) {
    const compact = text.replace(/[\s,;]/g, '');
    if (/^[A-Fa-f]+$/.test(compact) && compact.length > 1
      && slots.slice(start, start + compact.length).length === compact.length
      && slots.slice(start, start + compact.length).every(s => s.labels.length)) lines = compact.split('');
  }
  if (lines.length > slots.length - start) throw new Error(`Bu joydan ${slots.length - start} ta javob maydoni bor. Ro‘yxatda ${lines.length} ta qator kiritilgan.`);
  lines.forEach((line, index) => { if (line.trim()) edits.push(validated(slots[start + index], line)); });
  return edits;
}

export function applyDocumentKeys(document: TestDocument, edits: KeyEdit[]): TestDocument {
  // Validate the complete patch first. A bad row must never partially change a key.
  const slots = documentKeySlots(document.questions);
  for (const edit of edits) {
    const slot = slots.find(s => s.number === edit.number && s.part === edit.part);
    if (!slot) throw new Error('Javob maydoni topilmadi.');
    if (edit.value.trim()) validated(slot, edit.value);
  }
  return { ...document, questions: document.questions.map(q => {
    const changes = edits.filter(edit => edit.number === q.number);
    if (!changes.length) return q;
    if (q.parts.length) return { ...q, parts: q.parts.map(part => {
      const edit = changes.find(e => e.part === part.id);
      return edit ? { ...part, accepted_answers: edit.value.split('\n').map(v => v.trim()).filter(Boolean) } : part;
    }) };
    const value = changes[0].value;
    return q.kind === 'open' ? { ...q, accepted_answers: value.split('\n').map(v => v.trim()).filter(Boolean) }
      : { ...q, answer: value.trim().toUpperCase() };
  }) };
}
