import type { PartGrade } from './types';
import './part-feedback.css';

export function isPartial(credit?: number | null) {
  return credit != null && credit > 0 && credit < 1;
}

export function PartFeedback({ parts = [] }: { parts?: PartGrade[] }) {
  if (!parts.length) return null;
  return <div className="part-feedback">{parts.map(part => <p key={part.id}>
    <strong className={part.correct === null ? 'part-pending' : part.correct ? 'part-correct' : 'part-incorrect'}>{part.id}) {part.correct === null ? 'Tekshirilmoqda' : part.correct ? 'To‘g‘ri' : 'Noto‘g‘ri'}</strong>
    {part.feedback && <span>{part.feedback}</span>}
  </p>)}</div>;
}
