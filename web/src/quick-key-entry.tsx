import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { Icon } from './ui';
import { parseQuickKeys, slotLabel, type KeyEdit, type KeySlot } from './quick-keys';
import './quick-key-entry.css';

export function QuickKeyEntry({ slots, apply, pending, disabled = false, defaultOpen = false, initialPaste, pasteChanged, configure }: {
  slots: KeySlot[]; apply(edits: KeyEdit[]): void; pending(value: boolean): void; disabled?: boolean; defaultOpen?: boolean;
  initialPaste?: { text: string; start: string }; pasteChanged?(value: { text: string; start: string }): void;
  configure?(number: number): void;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const [tapChoices, setTapChoices] = useState(true);
  const [pasteOpen, setPasteOpen] = useState(Boolean(initialPaste?.text));
  const [text, setText] = useState(initialPaste?.text || '');
  const [startId, setStartId] = useState(initialPaste?.start || '');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [buffers, setBuffers] = useState<Record<string, { raw: string; canonical: string }>>({});
  const inputs = useRef(new Map<string, HTMLInputElement | HTMLTextAreaElement>());
  const notify = useRef(pending); notify.current = pending;
  const notifyPaste = useRef(pasteChanged); notifyPaste.current = pasteChanged;
  useEffect(() => { notifyPaste.current?.({ text, start: startId }); }, [text, startId]);
  useEffect(() => { notify.current(Boolean(text.trim())); }, [text]);
  useEffect(() => () => notify.current(false), []);
  const start = Math.max(0, slots.findIndex(s => s.id === startId));
  const preview = useMemo(() => {
    try { return { edits: parseQuickKeys(text, slots, start), error: '' }; }
    catch (error) { return { edits: [], error: error instanceof Error ? error.message : 'Kalitni tekshiring.' }; }
  }, [text, slots, start]);
  function next(index: number) { const slot = slots[index]; if (slot) inputs.current.get(slot.id)?.focus(); }
  function update(slot: KeySlot, value: string) {
    if (slot.labels.length) {
      value = value.toUpperCase();
      if (value && !slot.labels.includes(value)) { setError(`${slotLabel(slot)}: ${slot.labels.join(', ')} dan bittasini tanlang.`); return; }
    }
    else setBuffers(current => ({ ...current, [slot.id]: { raw: value, canonical: value.split('\n').map(v => v.trim()).filter(Boolean).join('\n') } }));
    setError(''); setNotice(''); apply([{ number: slot.number, ...(slot.part ? { part: slot.part } : {}), value }]);
  }
  return <details className="bulk-keys quick-key-entry" open={open} onToggle={e => setOpen(e.currentTarget.open)}>
    <summary><Icon name="grid" size={16} />Javoblarni tez kiritish<Icon name="chevron" size={16} /></summary>
    <div className="quick-entry-modes" role="group" aria-label="Javob kiritish usuli"><button className={tapChoices ? 'selected' : 'secondary'} aria-pressed={tapChoices} onClick={() => setTapChoices(true)}>Belgilash</button><button className={!tapChoices ? 'selected' : 'secondary'} aria-pressed={!tapChoices} onClick={() => setTapChoices(false)}>Yozish</button></div>
    <p className="field-hint">{tapChoices ? 'To‘g‘ri javobni bosing. Javoblar avtomatik saqlanadi.' : 'Raqam yozish shart emas. Harflar keyingi katakka o‘tadi. Enter — keyingi javob.'}</p>
    <button className="secondary quick-paste-toggle" disabled={disabled} aria-expanded={pasteOpen} onClick={() => setPasteOpen(value => !value)}><Icon name="copy" size={16} />Ro‘yxatni joylash</button>
    {pasteOpen && <div className="quick-paste-panel"><label className="field">Qaysi javobdan boshlansin?<select disabled={disabled} value={slots[start]?.id || ''} onChange={e => setStartId(e.target.value)}>{slots.map(slot => <option key={slot.id} value={slot.id}>{slotLabel(slot)}</option>)}</select></label>
      <label className="field">Javoblar ro‘yxati<textarea disabled={disabled} rows={5} value={text} onChange={e => { setText(e.target.value); setNotice(''); }} placeholder={'A\nB\nC\nqo‘shimcha\nsuv\nhavo'} /></label>
      <p className="field-hint">Har qatorda bitta javob. a/b uchun ikkita qator. Bo‘sh qator mavjud kalitni saqlaydi. Faqat variantli javoblarni ABCDA yoki A B C D A shaklida ham joylash mumkin.</p>
      {preview.error && <p className="quick-key-error" role="alert">{preview.error}</p>}
      {!!preview.edits.length && <div className="quick-key-preview" aria-label="Joylanadigan javoblar">{preview.edits.map(edit => <div key={`${edit.number}:${edit.part || ''}`}><strong>{slotLabel(edit)}</strong><span>{edit.value}</span></div>)}</div>}
      <div className="actions"><button className="secondary" disabled={disabled || !preview.edits.length || Boolean(preview.error)} onClick={() => { apply(preview.edits); setBuffers({}); setText(''); setError(''); setNotice(`${preview.edits.length} ta javob kiritildi.`); }}>{preview.edits.length || ''} javobni qo‘llash<Icon name="check" size={16} /></button>{text && <button className="quiet" disabled={disabled} onClick={() => setText('')}>Tozalash</button>}</div>
    </div>}
    {error && <p className="quick-key-error" role="alert">{error}</p>}{notice && <p className="field-hint" role="status">{notice}</p>}
    <div className="quick-key-grid" aria-label="Javoblar kataklari">{slots.map((slot, index) => {
      const buffer = buffers[slot.id];
      const value = buffer && (slot.value === buffer.canonical || slot.value === buffer.raw) ? buffer.raw : slot.value;
      if (tapChoices && slot.labels.length) return <div className="quick-key-tap-row" key={slot.id} data-key-number={slot.number}>{configure ? <button className="icon-button quick-configure" disabled={disabled} aria-label={`${slot.number}-savol turini o‘zgartirish`} onClick={() => configure(slot.number)}><strong>{slot.number}</strong><Icon name="settings" size={12} /></button> : <strong>{slot.number}</strong>}<div role="group" className={slot.labels.length > 4 ? 'extended-choices' : ''} aria-label={`${slotLabel(slot)} to‘g‘ri javobi`}>{slot.labels.map(label => <button disabled={disabled} key={label} aria-pressed={value === label} className={value === label ? 'selected' : 'secondary'} onClick={() => update(slot, label)}>{label}</button>)}</div></div>;
      const shared = { disabled, value, 'aria-label': `${slotLabel(slot)} to‘g‘ri javobi`, maxLength: 1000, spellCheck: false, autoCorrect: 'off', autoCapitalize: 'off',
        onKeyDown: (event: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
          if (event.nativeEvent.isComposing) return;
          if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); next(index + 1); }
          if (event.key === 'ArrowUp' && slot.labels.length) { event.preventDefault(); next(index - 1); }
          if (event.key === 'ArrowDown' && slot.labels.length) { event.preventDefault(); next(index + 1); }
        },
      };
      return <div className={'quick-key-row' + (slot.labels.length ? '' : ' quick-key-open')} key={slot.id} data-key-number={slot.number}>{configure ? <button type="button" className="icon-button quick-configure" disabled={disabled} aria-label={`${slotLabel(slot)} turini va javoblarini o‘zgartirish`} onClick={() => configure(slot.number)}><strong>{slot.number}{slot.part && <small>{slot.part}</small>}</strong><Icon name="settings" size={12} /></button> : <span>{slot.number}{slot.part && <small>{slot.part}</small>}</span>}{slot.labels.length
        ? <input {...shared} autoComplete="off" autoCapitalize="characters" maxLength={1} placeholder={slot.labels.join(' / ')} ref={node => { if (node) inputs.current.set(slot.id, node); else inputs.current.delete(slot.id); }}
          onFocus={event => event.currentTarget.select()}
          onChange={e => { const value = e.target.value.toUpperCase(); update(slot, value); if (slot.labels.includes(value)) next(index + 1); }}
          onPaste={event => { const value = event.clipboardData.getData('text'); if (value.trim().length > 1) { event.preventDefault(); setText(value); setStartId(slot.id); setPasteOpen(true); } }} />
        : <textarea {...shared} rows={Math.min(4, Math.max(1, value.split('\n').length))} placeholder={slot.part ? `${slot.part}) Javob` : 'To‘g‘ri javob'} ref={node => { if (node) inputs.current.set(slot.id, node); else inputs.current.delete(slot.id); }} onChange={e => update(slot, e.target.value)} />}</div>;
    })}</div>
  </details>;
}
