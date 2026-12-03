import { useEffect, useState } from 'react';
import { nextCompanionRotation, readCompanionRotation, type CompanionRotation } from './study-companion-rotation';

// Keep the appearance budget across home-page visits; remember the shuffled
// order across reopenings so students see every card before a repeat.
let appearances = 0;
let rotation: CompanionRotation | undefined;
const rotationKey = 'basirat.study-companion.rotation';

export function useStudyCompanion() {
  const [section, setSection] = useState<number | null>(null);
  useEffect(() => {
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    let timer: ReturnType<typeof setTimeout> | undefined;
    const clear = () => { clearTimeout(timer); setSection(null); };
    const schedule = (delay: number) => {
      clear();
      if (motion.matches || document.hidden || appearances >= 3) return;
      timer = setTimeout(() => {
        if (motion.matches || document.hidden || appearances >= 3) return;
        if (!rotation) {
          try { rotation = readCompanionRotation(window.localStorage.getItem(rotationKey)); }
          catch { rotation = readCompanionRotation(null); }
        }
        rotation = nextCompanionRotation(rotation);
        try { window.localStorage.setItem(rotationKey, JSON.stringify(rotation)); }
        catch { /* Continue with the in-memory rotation if storage is disabled. */ }
        appearances += 1;
        setSection(rotation.last);
        timer = setTimeout(() => schedule(30_000), 2_400);
      }, delay);
    };
    const idle = () => schedule(30_000);
    schedule(appearances === 0 ? 1_800 : 30_000);
    document.addEventListener('pointerdown', idle, { passive: true });
    document.addEventListener('keydown', idle);
    document.addEventListener('scroll', idle, { passive: true, capture: true });
    document.addEventListener('visibilitychange', idle);
    motion.addEventListener('change', idle);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('pointerdown', idle);
      document.removeEventListener('keydown', idle);
      document.removeEventListener('scroll', idle, true);
      document.removeEventListener('visibilitychange', idle);
      motion.removeEventListener('change', idle);
    };
  }, []);
  return section;
}

export function StudyCompanion() {
  return <span className="study-companion" aria-hidden="true">
    <svg className="study-cat" viewBox="0 0 64 48" fill="none" focusable="false">
      <path d="M12 26 10 4c0-2 2-3 4-1l13 11h10L50 3c2-2 4-1 4 1l-2 22v9c0 9-9 12-20 12S12 44 12 35Z" fill="#ead2e0" stroke="#571f3f" strokeWidth="2.5" strokeLinejoin="round" />
      <path d="m16 12 1 10 8-5Zm32 0-1 10-8-5Z" fill="#c992af" />
      <g className="study-cat-eyes" fill="#571f3f"><ellipse cx="23" cy="27" rx="2" ry="2.6" /><ellipse cx="41" cy="27" rx="2" ry="2.6" /></g>
      <path d="m29 32 3 2 3-2M32 34v3m-4 0q2 2 4 0 2 2 4 0M9 30l9 2m-9 3 9-1m37-4-9 2m9 3-9-1" stroke="#571f3f" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M15 43c0-5 10-5 10 0v4H15Z" fill="#ead2e0" stroke="#571f3f" strokeWidth="2" />
      <g className="study-cat-paw"><path d="M43 43V33c0-6 10-6 10 0v10c0 6-10 6-10 0Z" fill="#ead2e0" stroke="#571f3f" strokeWidth="2" /><path d="M47 32v3m3-3v3" stroke="#b8789c" strokeWidth="1.5" strokeLinecap="round" /></g>
    </svg>
  </span>;
}
