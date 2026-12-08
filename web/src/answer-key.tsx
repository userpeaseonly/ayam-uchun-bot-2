import { PricingFields, priceLabel } from './pricing';
import { useEffect, useRef, useState } from 'react';
import { api, ApiError, post, questionAnswered } from './api';
import type { Answers, Results, StudentQuestion, Visibility } from './types';
import { Alert, Icon, Loading, PageHeading, useConfirmation, useExitGuard, useTelegramBack } from './ui';
import { QuickKeyEntry } from './quick-key-entry';
import type { KeyEdit, KeySlot } from './quick-keys';
import { alternatives, blankKeyRow as blank, msKeyRows, splitAlternatives, type KeyRow } from './answer-key-format';
import './answer-key.css';

type KeyDraft = { price_uzs: number; title: string; visibility: Visibility; rows: KeyRow[]; request_key: string; paste_text: string; paste_start: string };
const errorText = (error: unknown) => error instanceof Error ? error.message : 'Amal bajarilmadi.';

function AlternativeEditor({ label, value, onChange }: { label: string; value: string; onChange(value: string): void }) {
  const [text, setText] = useState('');
  const [separator, setSeparator] = useState<'slash' | 'comma' | 'newline'>('slash');
  const [importOpen, setImportOpen] = useState(false);
  const items = value.split('\n');
  const preview = splitAlternatives(text, separator);
  function setItem(index: number, next: string) { onChange(items.map((item, i) => i === index ? next.replace(/[\r\n]/g, ' ') : item).join('\n')); }
  return <div className="alternative-editor"><strong>{label}</strong><p className="field-hint">Har bir to‘g‘ri javobni alohida kiriting.</p>
    {items.map((item, index) => <div className="alternative-row" key={index}><input aria-label={`${label} ${index + 1}`} value={item} maxLength={1000} onChange={event => setItem(index, event.target.value)} />{items.length > 1 && <button type="button" className="icon-button" aria-label={`${index + 1}-muqobil javobni o‘chirish`} onClick={() => onChange(items.filter((_, i) => i !== index).join('\n'))}><Icon name="close" size={16} /></button>}</div>)}
    <div className="actions"><button type="button" className="secondary" onClick={() => onChange(value + '\n')}>Muqobil javob qo‘shish</button><button type="button" className="quiet" aria-expanded={importOpen} onClick={() => { if (!importOpen) setText(value); setImportOpen(!importOpen); }}>Ro‘yxatdan ajratish</button></div>
    {importOpen && <div className="alternative-import"><label className="field">Javoblar ro‘yxati<textarea rows={3} value={text} onChange={e => setText(e.target.value)} /></label><label className="field">Ajratuvchi<select value={separator} onChange={e => setSeparator(e.target.value as typeof separator)}><option value="slash">/ belgi</option><option value="comma">Vergul</option><option value="newline">Yangi qator</option></select></label><p className="field-hint">Ajratishdan oldin har bir variantni tekshiring.</p>{preview.length > 0 && <ul>{preview.map((item, index) => <li key={index}>{item}</li>)}</ul>}<button type="button" className="secondary" disabled={preview.length < 2} onClick={() => { onChange(preview.join('\n')); setText(''); setImportOpen(false); }}>Javoblarni shu variantlarga almashtirish</button></div>}
  </div>;
}

export function AnswerKeyEditor({ back, published }: { back(): void; published(id: number): void }) {
  const [price, setPrice] = useState(0);
  const [title, setTitle] = useState('');
  const [visibility, setVisibility] = useState<Visibility>('public');
  const [rows, setRows] = useState<KeyRow[]>(Array.from({ length: 5 }, blank));
  const [configurationNumber, setConfigurationNumber] = useState(1);
  const [configurationOpen, setConfigurationOpen] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [quickPending, setQuickPending] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const publishing = useRef(false);
  const completed = useRef(false);
  const requestKey = useRef(crypto.randomUUID().replaceAll('-', ''));
  const requestPayload = useRef<string | null>(null);
  const confirm = useConfirmation();
  const [loaded, setLoaded] = useState(false);
  const [saveState, setSaveState] = useState('Saqlandi');
  const [paste, setPaste] = useState({ text: '', start: '' });
  const [initialPaste, setInitialPaste] = useState({ text: '', start: '' });
  const revision = useRef(0);
  const saved = useRef('');
  const conflicted = useRef(false);
  const queue = useRef<Promise<void> | null>(null);
  const latest = useRef<KeyDraft | null>(null);
  const snapshot: KeyDraft = { price_uzs: price, title, visibility, rows, request_key: requestKey.current, paste_text: paste.text, paste_start: paste.start };
  latest.current = snapshot;
  const serialized = JSON.stringify(snapshot);
  const dirty = loaded && serialized !== saved.current;
  async function load() {
    try {
      const value = await api<{ revision: number; draft: KeyDraft | null }>('/teacher/answer-key-draft');
      revision.current = value.revision;
      if (value.draft) {
        const d = value.draft; setPrice(d.price_uzs ?? 0); setTitle(d.title); setVisibility(d.visibility); setRows(d.rows); requestKey.current = d.request_key;
        const restored = { text: d.paste_text, start: d.paste_start }; setPaste(restored); setInitialPaste(restored);
        latest.current = d; saved.current = JSON.stringify(d);
      } else saved.current = JSON.stringify(latest.current);
      setLoaded(true); setError('');
    } catch (error) { setError(errorText(error)); }
  }
  useEffect(() => { void load(); }, []);
  async function save() {
    while (queue.current) await queue.current;
    if (!loaded || completed.current) return;
    if (conflicted.current) throw new Error('Qoralama boshqa oynada o‘zgargan. Bu oynadagi javoblarni nusxalab, qoralamani qayta oching.');
    const content = JSON.stringify(latest.current);
    if (content === saved.current) return;
    const task = (async () => {
      setSaveState('Saqlanmoqda…');
      try {
        const result = await api<{ revision: number }>('/teacher/answer-key-draft', { method: 'PUT', body: JSON.stringify({ draft: JSON.parse(content), revision: revision.current }) });
        revision.current = result.revision; saved.current = content; setSaveState('Saqlandi');
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) conflicted.current = true;
        setSaveState('Saqlanmadi'); throw error;
      }
    })();
    queue.current = task;
    try { await task; } finally { queue.current = null; }
  }
  useEffect(() => {
    if (!dirty || busy) return;
    const timer = setTimeout(() => void save().catch(error => setError(errorText(error))), 800);
    return () => clearTimeout(timer);
  }, [serialized, loaded, busy]);
  useEffect(() => {
    if (dirty) window.Telegram?.WebApp.enableClosingConfirmation();
    const warn = (event: BeforeUnloadEvent) => { if (dirty) { event.preventDefault(); event.returnValue = ''; } };
    window.addEventListener('beforeunload', warn);
    return () => { window.removeEventListener('beforeunload', warn); window.Telegram?.WebApp.disableClosingConfirmation(); };
  }, [dirty]);
  async function guard() {
    if (publishing.current) throw new Error('E’lon qilish tugashini kuting.');
    if (!completed.current) await save();
  }
  useExitGuard(guard);
  async function leave() { setBusy(true); try { await guard(); back(); } catch (error) { setError(errorText(error)); } finally { setBusy(false); } }
  useTelegramBack(() => { void leave(); });
  function change(index: number, patch: Partial<KeyRow>) { setRows(previous => previous.map((row, i) => i === index ? { ...row, ...patch } : row)); }
  async function count(value: number) {
    if (!Number.isInteger(value) || value < 5 || value > 44) return;
    if (value < rows.length && rows.slice(value).some(row => row.answer || row.accepted || row.a || row.b) && !await confirm({ title: 'Savollar soni kamaytirilsinmi?', description: `${value + 1}–${rows.length}-savollardagi kiritilgan javoblar olib tashlanadi.`, action: 'Kamaytirish', danger: true })) return;
    setRows(previous => Array.from({ length: value }, (_, i) => previous[i] || blank()));
  }
  const quickSlots: KeySlot[] = rows.flatMap((row, i) => row.kind === 'parts'
    ? (['a', 'b'] as const).map(part => ({ id: `${i + 1}:${part}`, number: i + 1, part, labels: [], value: row[part] }))
    : [{ id: String(i + 1), number: i + 1, labels: row.kind === 'choice' ? 'ABCDEF'.slice(0, row.optionCount).split('') : [], value: row.kind === 'choice' ? row.answer : row.accepted }]);
  function applyQuick(edits: KeyEdit[]) {
    setRows(previous => previous.map((row, i) => {
      const changes = edits.filter(edit => edit.number === i + 1);
      if (!changes.length) return row;
      if (row.kind === 'choice') return { ...row, answer: changes[0].value };
      if (row.kind === 'open') return { ...row, accepted: changes[0].value };
      return { ...row, ...Object.fromEntries(changes.filter(edit => edit.part === 'a' || edit.part === 'b').map(edit => [edit.part, edit.value])) };
    }));
    setError('');
  }
  function payload() {
    return { price_uzs: price, title: title.trim(), visibility, questions: rows.map((row, i) => ({ number: i + 1, kind: row.kind,
      ...(row.kind === 'choice' ? { answer: row.answer, option_count: row.optionCount } : row.kind === 'open' ? { accepted_answers: alternatives(row.accepted) } : { parts: [{ id: 'a', accepted_answers: alternatives(row.a) }, { id: 'b', accepted_answers: alternatives(row.b) }] }),
    })) };
  }
  async function publish() {
    setError('');
    if (quickPending) { setError('Avval ro‘yxatdagi javoblarni qo‘llang yoki ro‘yxatni tozalang.'); return; }
    if (!title.trim()) { setError('Test nomini kiriting.'); return; }
    if (!Number.isInteger(price) || price < 0 || price > 100000000) { setError('Test narxini butun so‘mda kiriting.'); return; }
    const missing = rows.findIndex(row => row.kind === 'choice' ? !row.answer : row.kind === 'open' ? !alternatives(row.accepted).length : !alternatives(row.a).length || !alternatives(row.b).length);
    if (missing >= 0) { setError(`${missing + 1}-savolning javob kalitini to‘ldiring.`); const field = document.querySelector<HTMLElement>(`[data-key-number="${missing + 1}"] input, [data-key-number="${missing + 1}"] textarea, [data-key-number="${missing + 1}"] button`); field?.scrollIntoView({ block: 'center' }); field?.focus(); return; }
    if (rows.filter(row => row.kind !== 'choice').length > 9) { setError('Ko‘pi bilan 9 ta ochiq yoki a/b savol mumkin.'); return; }
    setPreviewOpen(true); requestAnimationFrame(() => document.getElementById('key-publication-preview')?.scrollIntoView({ block: 'start' })); return;
  }
  async function confirmPublish() {
    if (!await confirm({ title: 'Testni e’lon qilish', description: `${priceLabel(price)}. Javob kalitini tekshirdingizmi? E’lon qilingach ushbu sessiya o‘zgarmaydi.`, action: 'Testni e’lon qilish' })) return;
    setPreviewOpen(false); publishing.current = true; setBusy(true);
    try {
      const key = payload(); const serialized = JSON.stringify(key);
      if (requestPayload.current !== null && requestPayload.current !== serialized) requestKey.current = crypto.randomUUID().replaceAll('-', '');
      requestPayload.current = serialized;
      latest.current = { ...latest.current!, request_key: requestKey.current };
      await save();
      const result = await post<{ test_id: number }>('/teacher/answer-keys', { key, request_key: requestKey.current, draft_revision: revision.current });
      completed.current = true; published(result.test_id);
    } catch (error) { setError(errorText(error)); } finally { publishing.current = false; setBusy(false); }
  }
  if (!loaded) return <>{error ? <Alert>{error}<button onClick={() => void load()}>Qayta urinish</button></Alert> : <Loading label="Qoralama ochilmoqda…" />}<button className="back-link" onClick={back}><Icon name="back" />O‘qituvchi kabineti</button></>;
  const ready = rows.filter(row => row.kind === 'choice' ? Boolean(row.answer) : row.kind === 'open' ? Boolean(alternatives(row.accepted).length) : Boolean(alternatives(row.a).length && alternatives(row.b).length)).length;
  return <div className="answer-key-editor">
    <PageHeading icon="chart" title="Javob kaliti" hint="Bot tekshiruvi (Rash)" back={() => void leave()} disabled={busy} backLabel="O‘qituvchi kabineti" />
    {error && <Alert>{error}<button className="quiet" onClick={() => void save().then(() => setError('')).catch(error => setError(errorText(error)))}>Saqlashni qayta urinish</button></Alert>}
    <fieldset className="editor-fields" disabled={busy}>
      <section className="card key-settings"><label className="field">Test nomi<input maxLength={300} value={title} onChange={e => setTitle(e.target.value)} placeholder="Masalan: Ona tili · 1-variant" /></label>
        <PricingFields price={price} change={setPrice} /><div className="key-settings-row"><label className="field">Savollar soni<select value={rows.length} onChange={e => void count(Number(e.target.value))}>{Array.from({ length: 40 }, (_, i) => <option key={i + 5} value={i + 5}>{i + 5}</option>)}</select></label><label className="field">Ko‘rinish<select value={visibility} onChange={e => setVisibility(e.target.value as Visibility)}><option value="public">Barcha uchun ochiq</option><option value="unlisted">Faqat havola orqali</option></select></label></div>
        <button className="secondary" onClick={async () => { if (!(rows.some(row => row.answer || row.accepted || row.a || row.b) || paste.text.trim()) || await confirm({ title: 'MS shakliga o‘tilsinmi?', description: 'Hozirgi kalit o‘rniga 35 ta variantli, 4 ta ochiq va 5 ta a/b savol yaratiladi.', action: 'MS shaklini tanlash' })) setRows(msKeyRows()); }}>MS: 35 variantli · 4 ochiq · 5 a/b</button>
      </section>
      <section className="card key-entry-card"><QuickKeyEntry slots={quickSlots} apply={applyQuick} pending={setQuickPending} disabled={busy} defaultOpen initialPaste={initialPaste} pasteChanged={setPaste} configure={number => { setConfigurationNumber(number); setConfigurationOpen(true); requestAnimationFrame(() => document.getElementById('key-configuration')?.scrollIntoView({ block: 'start' })); }} /></section>
      <details id="key-configuration" className="card key-configuration" open={configurationOpen} onToggle={event => setConfigurationOpen(event.currentTarget.open)}><summary>Savol turi va muqobil javoblar</summary>
      <label className="field">Qaysi savol?<select value={Math.min(configurationNumber, rows.length)} onChange={event => setConfigurationNumber(Number(event.target.value))}>{rows.map((_, i) => <option key={i} value={i + 1}>{i + 1}-savol</option>)}</select></label>
      <p className="field-hint">Ochiq javoblar kalit bilan solishtiriladi. Muqobil to‘g‘ri javoblarni alohida qo‘shing. a va b alohida tekshiriladi.</p>
      <div className="key-rows">{rows.map((row, i) => i + 1 === Math.min(configurationNumber, rows.length) ? <section className="key-row" key={i} id={`key-${i + 1}`}>
        <div className="key-row-heading"><strong>{i + 1}-savol</strong><select aria-label={`${i + 1}-savol turi`} value={row.kind} onChange={e => change(i, { kind: e.target.value as KeyRow['kind'] })}><option value="choice">Variantli</option><option value="open">Ochiq javob</option><option value="parts">a / b</option></select></div>
        {row.kind === 'choice' ? <><label className="key-option-count">Variantlar<select aria-label={`${i + 1}-savol variantlar soni`} value={row.optionCount} onChange={e => { const n = Number(e.target.value); change(i, { optionCount: n, answer: 'ABCDEF'.slice(0, n).includes(row.answer) ? row.answer : '' }); }}><option value={4}>A–D</option><option value={5}>A–E</option><option value={6}>A–F</option></select></label><div className="sheet-choices" role="group" aria-label={`${i + 1}-savol to‘g‘ri javobi`}>{'ABCDEF'.slice(0, row.optionCount).split('').map(label => <button key={label} aria-pressed={row.answer === label} className={row.answer === label ? 'selected' : 'secondary'} onClick={() => change(i, { answer: label })}>{label}</button>)}</div></> : row.kind === 'open' ? <AlternativeEditor label="Qabul qilinadigan javoblar" value={row.accepted} onChange={value => change(i, { accepted: value })} /> : <div className="key-parts">{(['a', 'b'] as const).map(part => <AlternativeEditor key={part} label={`${part}) Javoblar`} value={row[part]} onChange={value => change(i, { [part]: value })} />)}</div>}
      </section> : null)}</div></details>
    </fieldset>
    {previewOpen && <section id="key-publication-preview" className="card key-preview" aria-label="Nashrdan oldin javob kaliti"><h2>Nashrdan oldin tekshiring</h2><p>Har bir javob va savol turini tekshiring. O‘quvchiga faqat mos javob maydonlari ko‘rinadi. Vergul yoki / bitta javobning bir qismi sifatida saqlanadi; muqobil javoblarni alohida qo‘shing.</p><ol>{rows.map((row, index) => <li key={index}><strong>{index + 1}. {row.kind === 'choice' ? `Variantli (A–${'ABCDEF'[row.optionCount - 1]})` : row.kind === 'open' ? 'Ochiq' : 'a / b'}</strong><span>{row.kind === 'choice' ? row.answer : row.kind === 'open' ? alternatives(row.accepted).join(' · ') : `a) ${alternatives(row.a).join(' · ')}; b) ${alternatives(row.b).join(' · ')}`}</span></li>)}</ol><div className="actions"><button type="button" className="secondary" onClick={() => setPreviewOpen(false)}>Tahrirlash</button><button type="button" onClick={() => void confirmPublish()} disabled={busy}>Tasdiqlash va e’lon qilish</button></div></section>}
    <footer className="sticky attempt-footer"><span className="key-save-status" role="status">{dirty ? saveState === 'Saqlanmadi' ? saveState : 'Saqlanmoqda…' : saveState}<small>{ready}/{rows.length} javob kiritilgan</small></span><button className="success-action" disabled={busy} onClick={() => void publish()}>{busy ? publishing.current ? 'E’lon qilinmoqda…' : 'Saqlanmoqda…' : 'Testni e’lon qilish'}<Icon name="check" size={17} /></button></footer>
  </div>;
}

export function AnswerSheet({ questions, answers, change, disabled, review }: { questions: StudentQuestion[]; answers: Answers; change(number: number, value: string | Record<string, string>): void; disabled: boolean; review(): void }) {
  const count = questions.filter(q => questionAnswered(q.parts, answers[q.number])).length;
  return <>
    <p className="field-hint">Qog‘ozdagi javoblaringizni belgilang. Topshirgach ularni o‘zgartirib bo‘lmaydi.</p>
    <div className="attempt-progress"><div className="progress-label"><span><strong>{count}</strong> / {questions.length} javob berilgan</span></div><progress aria-label="Javob berilgan savollar" value={count} max={questions.length} /></div>
    <fieldset className="editor-fields answer-sheet" disabled={disabled}>
      {questions.map(q => {
        const value = answers[q.number]; const parts = typeof value === 'object' ? value : {};
        return <section className="card sheet-row" key={q.number} id={`sheet-answer-${q.number}`} tabIndex={-1}>
          <strong>{q.number}-savol</strong>
          {q.kind !== 'open' ? <div className="sheet-choices" role="group" aria-label={`${q.number}-savol javobi`}>{q.options.map(option => <button key={option.label} aria-pressed={value === option.label} className={value === option.label ? 'selected' : 'secondary'} onClick={() => change(q.number, value === option.label ? '' : option.label)}>{option.label}</button>)}</div> : q.parts.length ? <div className="key-parts">{q.parts.map(part => <label className="field" key={part.id}>{part.id}) Javobingiz<input maxLength={10000} value={parts[part.id] || ''} onChange={e => change(q.number, { ...parts, [part.id]: e.target.value })} /></label>)}</div> : <label className="field">Javobingiz<input maxLength={10000} value={typeof value === 'string' ? value : ''} onChange={e => change(q.number, e.target.value)} /></label>}
        </section>;
      })}
    </fieldset>
    <footer className="sticky attempt-footer"><span className="muted">Javoblar avtomatik saqlanadi</span><button disabled={disabled} onClick={review}>Tekshirish va topshirish<Icon name="arrow" size={17} /></button></footer>
  </>;
}

export function PublishedAnswerKey({ questions }: { questions: Results['questions'] }) {
  return <details className="card published-answer-key"><summary>Javob kaliti · Faqat sizga ko‘rinadi</summary><p className="field-hint">Bu sessiyaning kaliti nashr qilinganda saqlangan.</p><div className="published-key-rows">{questions.map(q => {
    const content = JSON.parse(q.content_json || '{}') as { accepted_answers?: string[]; parts?: { id: string; accepted_answers: string[] }[] };
    return <div key={q.question_num}><strong>{q.question_num}.</strong><span>{q.correct_answer || (content.parts?.length ? content.parts.map(part => `${part.id}) ${part.accepted_answers.join(' / ')}`).join(' · ') : content.accepted_answers?.join(' / '))}</span></div>;
  })}</div></details>;
}
