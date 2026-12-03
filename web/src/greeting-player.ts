export type GreetingFrame = { text: string; index: number; phase: 'hold' | 'erase' | 'type' };

export function greetingMessages(firstName: string, hour: number): string[] {
  const name = Array.from(firstName.trim() || 'Do‘stim').slice(0, 24).join('');
  const salutation = hour < 5 || hour >= 18 ? 'Xayrli kech' : hour < 12 ? 'Xayrli tong' : 'Xayrli kun';
  return [
    `${salutation}, ${name}! Mashq qilamizmi?`,
    `${name}, bir savoldan boshlaymizmi?`,
    'Bugun qaysi bo‘limni tanlaysiz?',
    'Ona tilidan bilimingizni sinab ko‘ring.',
    'Shoshilmang, savolni diqqat bilan o‘qing.',
    'Mashq bilan ishonch ham ortadi.',
    `${name}, yangi sinovni sinab ko‘ramizmi?`,
    'Har bir javobdan nimadir o‘rganamiz.',
    'Bugungi mashqni o‘z sur’atingizda boshlang.',
    'Qiyin savollar ham mashq bilan osonlashadi.',
    'Xato qilish mumkin. Muhimi, o‘rganish.',
    'Tayyormisiz? O‘zingizni sinab ko‘ring.',
  ];
}

export function greetingStart(count: number, previous: number | null, random = Math.random): number {
  if (count <= 1) return 0;
  if (previous !== null && Number.isInteger(previous) && previous >= 0 && previous < count)
    return (previous + 1 + Math.floor(random() * (count - 1))) % count;
  return Math.floor(random() * count);
}

// A small timer player independent of React, so pause, cleanup and timing can be
// tested without a browser. There is only one scheduled frame at any time.
export function createGreetingPlayer(messages: string[], initial: number, render: (frame: GreetingFrame) => void, random = Math.random) {
  let index = initial;
  let text = messages[index];
  let remaining: number[] = [];
  let timer: ReturnType<typeof setTimeout> | undefined;
  let paused = false;
  let reduced = false;
  let destroyed = false;
  const emit = (phase: GreetingFrame['phase']) => render({ text, index, phase });
  const later = (callback: () => void, delay: number) => { timer = setTimeout(callback, delay); };
  const next = () => {
    if (!remaining.length) remaining = messages.map((_, i) => i).filter(i => i !== index);
    return remaining.splice(Math.floor(random() * remaining.length), 1)[0];
  };
  const hold = () => {
    text = messages[index]; emit('hold');
    if (!paused && !destroyed && messages.length > 1) later(change, 5_000 + Math.floor(random() * 2_001));
  };
  const type = () => {
    const full = Array.from(messages[index]);
    const length = Array.from(text).length;
    if (length >= full.length) { hold(); return; }
    text = full.slice(0, length + 1).join(''); emit('type'); later(type, 18);
  };
  const erase = (target: number) => {
    const letters = Array.from(text);
    if (!letters.length) { index = target; type(); return; }
    text = letters.slice(0, -1).join(''); emit('erase'); later(() => erase(target), 12);
  };
  const change = () => {
    const target = next();
    if (reduced) { index = target; hold(); }
    else erase(target);
  };
  hold();
  return {
    configure(options: { paused: boolean; reduced: boolean }) {
      if (destroyed || (options.paused === paused && options.reduced === reduced)) return;
      clearTimeout(timer); paused = options.paused; reduced = options.reduced; hold();
    },
    destroy() { destroyed = true; clearTimeout(timer); },
  };
}
