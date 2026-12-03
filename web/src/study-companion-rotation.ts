export type CompanionRotation = { remaining: number[]; last: number | null };

export function readCompanionRotation(value: string | null): CompanionRotation {
  try {
    const parsed = JSON.parse(value ?? 'null');
    if (parsed && Array.isArray(parsed.remaining)
      && parsed.remaining.every((n: unknown) => n === 0 || n === 1 || n === 2)
      && new Set(parsed.remaining).size === parsed.remaining.length
      && (parsed.last === null || parsed.last === 0 || parsed.last === 1 || parsed.last === 2)
      && !parsed.remaining.includes(parsed.last)) return parsed;
  } catch { /* An unavailable or older saved rotation must not block the page. */ }
  return { remaining: [], last: null };
}

export function nextCompanionRotation(current: CompanionRotation, random = Math.random): CompanionRotation {
  const remaining = [...current.remaining];
  if (!remaining.length) {
    remaining.push(0, 1, 2);
    for (let i = remaining.length - 1; i > 0; i--) {
      const j = Math.floor(random() * (i + 1));
      [remaining[i], remaining[j]] = [remaining[j], remaining[i]];
    }
    // Avoid an immediate repeat at the boundary between shuffled rounds.
    if (remaining[0] === current.last) [remaining[0], remaining[1]] = [remaining[1], remaining[0]];
  }
  return { last: remaining.shift()!, remaining };
}
