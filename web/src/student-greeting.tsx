import { useEffect, useMemo, useRef, useState } from 'react';
import { createGreetingPlayer, greetingMessages, greetingStart, type GreetingFrame } from './greeting-player';
import { Icon } from './ui';
import './student-greeting.css';

const savedGreetingKey = 'basirat.greeting.last';

export function StudentGreeting({ firstName }: { firstName: string }) {
  const messages = useMemo(() => greetingMessages(firstName, new Date().getHours()), [firstName]);
  const [frame, setFrame] = useState<GreetingFrame>(() => ({ text: messages[0], index: 0, phase: 'hold' }));
  const [paused, setPaused] = useState(false);
  const pausedRef = useRef(paused); pausedRef.current = paused;
  const sync = useRef<(() => void) | null>(null);
  useEffect(() => {
    let previous: number | null = null;
    try {
      const saved = window.localStorage.getItem(savedGreetingKey);
      if (saved !== null) previous = Number(saved);
    } catch { /* Storage is optional in Telegram WebViews. */ }
    const media = window.matchMedia('(prefers-reduced-motion: reduce)');
    let written: number | null = null;
    const player = createGreetingPlayer(messages, greetingStart(messages.length, previous), value => {
      setFrame(value);
      if (value.phase === 'hold' && written !== value.index) {
        written = value.index;
        try { window.localStorage.setItem(savedGreetingKey, String(value.index)); } catch { /* Keep rotating without storage. */ }
      }
    });
    const update = () => player.configure({ paused: pausedRef.current || document.hidden, reduced: media.matches });
    sync.current = update;
    update();
    document.addEventListener('visibilitychange', update);
    media.addEventListener('change', update);
    return () => { sync.current = null; player.destroy(); document.removeEventListener('visibilitychange', update); media.removeEventListener('change', update); };
  }, [messages]);
  useEffect(() => { sync.current?.(); }, [paused]);
  const label = paused ? 'Xabarlarni davom ettirish' : 'Xabarlarni to‘xtatish';
  return <div className="catalog-greeting rotating-greeting">
    <button className="greeting-symbol greeting-control" type="button" aria-label={label} aria-pressed={paused} title={label} onClick={() => setPaused(value => !value)}>
      {paused ? <svg className="icon" width="19" height="19" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m9 5 10 7-10 7Z" fill="currentColor" /></svg> : <Icon name="spark" size={20} />}
    </button>
    <h1 className="rotating-greeting-text">
      <span className="sr-only">{firstName}, Basiratga xush kelibsiz!</span>
      {messages.map(message => <span className="greeting-size-guide" aria-hidden="true" key={message}>{message}</span>)}
      <span className="greeting-visible" aria-hidden="true" data-phase={frame.phase}>{frame.text}<span className="greeting-caret" /></span>
    </h1>
  </div>;
}
