export type KeyRow = { kind: 'choice' | 'open' | 'parts'; answer: string; optionCount: number; accepted: string; a: string; b: string };
export const blankKeyRow = (): KeyRow => ({ kind: 'choice', answer: '', optionCount: 4, accepted: '', a: '', b: '' });
export const msKeyRows = (): KeyRow[] => Array.from({ length: 44 }, (_, i) => ({ ...blankKeyRow(), kind: i < 35 ? 'choice' : i < 39 ? 'open' : 'parts', optionCount: i >= 32 && i < 35 ? 6 : 4 }));
export const alternatives = (text: string) => text.split('\n').map(s => s.trim()).filter(Boolean);
export const splitAlternatives = (text: string, separator: 'slash' | 'comma' | 'newline') => text.split(separator === 'slash' ? '/' : separator === 'comma' ? ',' : '\n').map(s => s.trim()).filter(Boolean);
