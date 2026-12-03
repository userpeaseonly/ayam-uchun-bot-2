import { useLayoutEffect, useRef, type TextareaHTMLAttributes } from 'react';

// Keep short teacher answers compact while leaving long source text editable.
function fit(element: HTMLTextAreaElement) {
  element.style.height = 'auto';
  const border = element.offsetHeight - element.clientHeight;
  const height = element.scrollHeight + border;
  element.style.height = `${Math.min(height, 320)}px`;
  element.style.overflowY = height > 320 ? 'auto' : 'hidden';
}

export function TeacherTextarea(props: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => { if (ref.current) fit(ref.current); }, [props.value]);
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element) return;
    let width = element.clientWidth;
    const observer = new ResizeObserver(() => {
      if (element.clientWidth !== width) { width = element.clientWidth; fit(element); }
    });
    observer.observe(element);
    // Closed disclosures have no usable width until opened.
    const disclosures: HTMLDetailsElement[] = [];
    for (let parent = element.parentElement; parent; parent = parent.parentElement) {
      if (parent instanceof HTMLDetailsElement) disclosures.push(parent);
    }
    const opened = () => { if (element.getClientRects().length) fit(element); };
    disclosures.forEach(details => details.addEventListener('toggle', opened));
    return () => {
      observer.disconnect();
      disclosures.forEach(details => details.removeEventListener('toggle', opened));
    };
  }, []);
  return <textarea {...props} ref={ref} />;
}
