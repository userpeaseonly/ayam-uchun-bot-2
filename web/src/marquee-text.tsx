import { useEffect, useRef, useState, type CSSProperties } from 'react';
import './marquee-text.css';

/** One accessible copy of a title; movement is limited to its measured overflow. */
export function MarqueeText({ text }: { text: string }) {
  const wrap = useRef<HTMLSpanElement>(null);
  const content = useRef<HTMLSpanElement>(null);
  const [distance, setDistance] = useState(0);
  const [running, setRunning] = useState(false);
  useEffect(() => {
    const box = wrap.current, label = content.current;
    if (!box || !label) return;
    let alive = true, visible = true;
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const measure = () => {
      if (alive) setDistance(Math.max(0, Math.ceil(label.scrollWidth - box.clientWidth)));
    };
    const update = () => { if (alive) setRunning(visible && !document.hidden && !motion.matches); };
    const resize = new ResizeObserver(measure);
    resize.observe(box); resize.observe(label);
    const intersection = new IntersectionObserver(entries => { visible = entries[0].isIntersecting; update(); });
    intersection.observe(box);
    motion.addEventListener('change', update);
    document.addEventListener('visibilitychange', update);
    document.fonts?.addEventListener('loadingdone', measure);
    void document.fonts?.ready.then(measure);
    measure(); update();
    return () => {
      alive = false; resize.disconnect(); intersection.disconnect();
      motion.removeEventListener('change', update);
      document.removeEventListener('visibilitychange', update);
      document.fonts?.removeEventListener('loadingdone', measure);
    };
  }, [text]);
  const style = {
    '--marquee-distance': `${-distance}px`,
    '--marquee-duration': `${Math.max(8, distance * 2 / 28 + 4)}s`,
    '--marquee-play-state': running ? 'running' : 'paused',
  } as CSSProperties;
  return <span className={'marquee-text' + (distance > 1 ? ' marquee-active' : '')} ref={wrap} title={text} style={style}>
    <span className="marquee-text-content" ref={content} key={text}>{text}</span>
  </span>;
}
