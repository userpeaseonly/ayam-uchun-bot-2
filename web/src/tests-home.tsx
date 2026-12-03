import { useEffect, useState, type ReactNode } from 'react';
import { StudentCatalog } from './platform';
import { Practice } from './practice';
import type { StudentTest } from './types';
import { Icon } from './ui';
import { StudyCompanion, useStudyCompanion } from './study-companion';
import { StudentGreeting } from './student-greeting';
import './tests-home.css';

type TestSection = 'practice' | 'exams' | 'checker';

export function TestSections({ firstName, open }: { firstName: string; open(section: TestSection): void }) {
  const companion = useStudyCompanion();
  return <div className="catalog-home tests-home">
    <StudentGreeting firstName={firstName} />
    <nav className="test-sections" aria-label="Test bo‘limlari">
      <div className="test-section-slot">
        {companion === 0 && <StudyCompanion />}
        <button className="practice-entry test-section-entry" onClick={() => open('practice')}><Icon name="grid" size={23} /><span><strong>Mavzulashtirilgan testlar</strong><small>Imtihon savollari · Vaqtsiz mashq</small></span><Icon name="arrow" size={18} /></button>
      </div>
      <div className="test-section-slot">
        {companion === 1 && <StudyCompanion />}
        <button className="practice-entry test-section-entry" onClick={() => open('exams')}><Icon name="book" size={23} /><span><strong>MS yangi testlar</strong><small>To‘liq imtihon sinovlari</small></span><Icon name="arrow" size={18} /></button>
      </div>
      <div className="test-section-slot">
        {companion === 2 && <StudyCompanion />}
        <button className="practice-entry test-section-entry" onClick={() => open('checker')}><Icon name="chart" size={23} /><span><strong>Bot tekshiruvi (Rash)</strong><small>Qog‘ozdagi test · Javoblarni tekshirish</small></span><Icon name="arrow" size={18} /></button>
      </div>
    </nav>
  </div>;
}

export function StudentTests({ firstName, initialHandle, onFocus, renderAttempt }: {
  firstName: string; initialHandle: string | null; onFocus(value: boolean): void;
  renderAttempt(test: StudentTest, back: () => void, done: () => void): ReactNode;
}) {
  const [section, setSection] = useState<TestSection | 'home'>(() => initialHandle ? 'exams' : 'home');
  useEffect(() => { window.scrollTo({ top: 0 }); }, [section]);
  if (section === 'practice') return <Practice back={() => setSection('home')} onFocus={onFocus} />;
  if (section === 'checker') return <StudentCatalog section="tests" assessmentKind="answer_key" initialHandle={null} onFocus={onFocus} renderAttempt={renderAttempt} back={() => setSection('home')} />;
  if (section === 'exams') return <StudentCatalog section="tests" initialHandle={initialHandle} onFocus={onFocus} renderAttempt={renderAttempt} back={() => setSection('home')} />;
  return <TestSections firstName={firstName} open={setSection} />;
}
