import { useEffect, useRef, useState, type FormEvent } from 'react';
import { api, post } from './api';
import { Alert, Icon, Loading, PageControls, usePagedList } from './ui';
import { cardDigits, expiryDigits, tokenizeCard, sendCardCode, verifyCardCode, validCard } from './payme-client';
import './payments.css';
import './payme-card.css';

type Order = { id: string; status: string; amount_uzs: number; created_at: number; receipt_id: string | null; issue: string | null; can_pay: boolean; can_cancel: boolean };
type History = { settings: { enabled: boolean; merchant_id: string | null; terms_version: string; terms_text: string; support_url: string | null }; orders: Order[] };
const messages: Record<string, string> = { creating: 'Buyurtma tayyorlanmoqda', ready: 'Karta tasdig‘i kutilmoqda', pending: 'Payme tasdig‘i kutilmoqda', paid: 'Sinov to‘lovi tasdiqlandi', cancelling: 'Bekor qilish tasdig‘i kutilmoqda', cancelled: 'Sinov bekor qilindi', refunded: 'Sinov to‘lovi qaytarildi', expired: 'Buyurtma muddati tugadi', review: 'Buyurtmani yordam xizmati tekshirishi kerak' };
const activeStatuses = ['creating', 'ready', 'pending', 'cancelling', 'review', 'expired'];
const errorText = (error: unknown) => error instanceof Error ? error.message : 'So‘rov bajarilmadi.';
const newKey = () => crypto.randomUUID().replaceAll('-', '');

export function PaymeCardCheckout() {
  const [history, setHistory] = useState<History | null>(null);
  const [order, setOrder] = useState<Order | null>(null);
  const [stage, setStage] = useState<'card' | 'code' | 'status'>('card');
  const [number, setNumber] = useState('');
  const [expire, setExpire] = useState('');
  const [code, setCode] = useState('');
  const [phone, setPhone] = useState('');
  const [accepted, setAccepted] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [smsWait, setSmsWait] = useState(0);
  const token = useRef('');
  const key = useRef('');
  const working = useRef(false);
  const refreshing = useRef(false);
  const alive = useRef(true);
  const selected = useRef<string | null>(null);
  const terms = useRef('');
  const epoch = useRef(0);
  const page = usePagedList(history?.orders || [], 3, 0);

  function select(item: Order | null) { selected.current = item?.id || null; setOrder(item); }
  function clearCard() { token.current = ''; setNumber(''); setExpire(''); setCode(''); setPhone(''); }
  async function refresh() {
    if (refreshing.current || working.current) return;
    const currentEpoch = epoch.current;
    refreshing.current = true;
    try {
      let data = await api<History>('/payme-subscribe');
      if (!alive.current || working.current || currentEpoch !== epoch.current) return;
      const pending = data.orders.find(item => ['creating', 'pending', 'cancelling'].includes(item.status));
      if (pending) {
        await post('/payme-subscribe/refresh', { order_id: pending.id });
        data = await api<History>('/payme-subscribe');
        if (!alive.current || working.current || currentEpoch !== epoch.current) return;
      }
      if (terms.current && terms.current !== data.settings.terms_version) setAccepted(false);
      terms.current = data.settings.terms_version;
      setHistory(data);
      const current = data.orders.find(item => item.id === selected.current) || data.orders.find(item => activeStatuses.includes(item.status));
      if (current) {
        select(current);
        if (!current.can_pay) { token.current = ''; setCode(''); setStage('status'); }
      }
    } catch (cause) { if (alive.current) setError(errorText(cause)); }
    finally { refreshing.current = false; }
  }
  useEffect(() => {
    alive.current = true;
    void refresh();
    const update = () => { if (document.visibilityState === 'visible') void refresh(); };
    const timer = setInterval(update, 5000);
    window.addEventListener('online', update); window.addEventListener('focus', update);
    document.addEventListener('visibilitychange', update);
    return () => { alive.current = false; ++epoch.current; token.current = ''; clearInterval(timer); window.removeEventListener('online', update); window.removeEventListener('focus', update); document.removeEventListener('visibilitychange', update); };
  }, []);
  useEffect(() => {
    if (!smsWait) return;
    const timer = setTimeout(() => setSmsWait(value => Math.max(0, value - 1)), 1000);
    return () => clearTimeout(timer);
  }, [smsWait]);

  async function run(action: () => Promise<void>) {
    if (working.current) return;
    working.current = true; ++epoch.current; setBusy(true); setError('');
    try { await action(); } catch (cause) { if (alive.current) setError(errorText(cause)); }
    finally { working.current = false; if (alive.current) { setBusy(false); void refresh(); } }
  }
  async function start(event: FormEvent) {
    event.preventDefault();
    if (!history?.settings.enabled || !history.settings.merchant_id || !accepted || !validCard(number, expire)) return;
    await run(async () => {
      key.current ||= newKey();
      const item = order?.can_pay ? order : await post<Order>('/payme-subscribe/create', {
        request_key: key.current, accepted_terms: true, terms_version: history.settings.terms_version,
      });
      if (!alive.current) return;
      select(item);
      if (!item.can_pay) { clearCard(); setStage('status'); return; }
      const card = await tokenizeCard(history.settings.merchant_id!, number, expire);
      if (!alive.current) return;
      token.current = card.token;
      setNumber(''); setExpire(''); setStage('code'); setSmsWait(30);
      setPhone(await sendCardCode(history.settings.merchant_id!, token.current));
    });
  }
  async function confirm(event: FormEvent) {
    event.preventDefault();
    if (!history?.settings.merchant_id || !order?.can_pay || !token.current || !/^\d{6}$/.test(code) || !accepted) return;
    await run(async () => {
      const otp = code; setCode('');
      const verified = await verifyCardCode(history.settings.merchant_id!, token.current, otp);
      if (!alive.current) return;
      // From this point an interrupted response may hide a successful debit.
      // Forget the token and consult the server instead of replaying the charge.
      token.current = ''; setStage('status');
      try {
        const result = await post<Order>('/payme-subscribe/pay', { order_id: order.id, token: verified });
        if (alive.current) select(result);
      } finally { key.current = ''; }
    });
  }
  function restart() { ++epoch.current; clearCard(); select(null); key.current = ''; setAccepted(false); setStage('card'); setError(''); }
  return <section className="card payment-panel payme-card-panel" aria-label="Payme karta bilan sinov to‘lovi">
    <div className="payme-card-heading"><div><span className="eyebrow">PAYME · SANDBOX</span><h2>Karta bilan sinov</h2></div><img src="/payme.svg" alt="Payme" width="88" height="28" /></div>
    <p>1 000 so‘m · haqiqiy pul yechilmaydi</p>
    {error && <Alert>{error}<button className="quiet" disabled={busy} onClick={() => { setError(''); void refresh(); }}>Holatni tekshirish</button></Alert>}
    {!history ? !error && <Loading label="Payme yuklanmoqda…" /> : <>
      <p className="payme-sandbox-notice">Faqat sinov kartasi. Test yoki obuna ochilmaydi.</p>
      {order && <div className={'payme-order-state payment-' + order.status} role="status"><Icon name={order.status === 'paid' || order.status === 'refunded' ? 'check' : 'file'} size={20} /><div><strong>{messages[order.status] || 'Payme holati tekshirilmoqda'}</strong><small>Buyurtma: {order.id}</small></div></div>}
      {(!order || order.can_pay) && stage === 'card' && history.settings.enabled && <form className="payme-card-form" onSubmit={event => void start(event)} autoComplete="off">
        <label>Karta raqami<input aria-label="Karta raqami" inputMode="numeric" autoComplete="off" value={number.replace(/(.{4})/g, '$1 ').trim()} onChange={event => setNumber(cardDigits(event.target.value))} placeholder="0000 0000 0000 0000" disabled={busy} required /></label>
        <label>Amal qilish muddati<input aria-label="Amal qilish muddati" className="payme-expiry" inputMode="numeric" autoComplete="off" value={expire.length > 2 ? expire.slice(0, 2) + '/' + expire.slice(2) : expire} onChange={event => setExpire(expiryDigits(event.target.value))} placeholder="OO/YY" disabled={busy} required /></label>
        <details className="payment-terms"><summary>Sinov shartlari</summary><p>{history.settings.terms_text}</p></details>
        <label className="payment-consent"><input type="checkbox" checked={accepted} onChange={event => setAccepted(event.target.checked)} disabled={busy} /><span>Karta egasining ruxsati bor. Sinov shartlariga roziman.</span></label>
        <button className="full-width" disabled={busy || !accepted || !validCard(number, expire)}>{busy ? 'Payme bilan bog‘lanmoqda…' : 'SMS kodini olish'}<Icon name="send" size={17} /></button>
      </form>}
      {stage === 'code' && order?.can_pay && <form className="payme-card-form" onSubmit={event => void confirm(event)} autoComplete="off"><p>{phone || 'Karta egasining telefoniga'} yuborilgan SMS kodini kiriting.</p><label>SMS kodi<input aria-label="SMS kodi" autoFocus inputMode="numeric" autoComplete="one-time-code" value={code} onChange={event => setCode(event.target.value.replace(/\D/g, '').slice(0, 6))} placeholder="000000" disabled={busy} required /></label>
        <button className="full-width success-action" disabled={busy || !/^\d{6}$/.test(code)}>{busy ? 'Tasdiqlanmoqda…' : '1 000 so‘m · Sinovni tasdiqlash'}</button>
        <div className="actions"><button type="button" className="quiet" disabled={busy || smsWait > 0} onClick={() => void run(async () => { setSmsWait(30); setPhone(await sendCardCode(history.settings.merchant_id!, token.current)); })}>{smsWait ? `Yangi kod · ${smsWait}s` : 'Kodni qayta yuborish'}</button><button type="button" className="quiet" disabled={busy} onClick={() => { clearCard(); setStage('card'); }}>Boshqa karta</button></div>
      </form>}
      {stage === 'status' && order?.can_pay && <button className="secondary full-width" disabled={busy} onClick={() => setStage('card')}>Kartani qayta kiritish</button>}
      {order && ['creating', 'pending', 'cancelling'].includes(order.status) && <p className="muted">Natija tekshirilmoqda. Qayta to‘lov boshlamang; bu oynani keyinroq ochsangiz ham holat saqlanadi.</p>}
      {order?.status === 'review' && <p className="muted">Qayta to‘lov boshlamang. Buyurtma raqami bilan yordamga yozing.</p>}
      {order?.can_cancel && <button className="quiet" disabled={busy} onClick={() => void run(async () => { clearCard(); setStage('status'); select(await post('/payme-subscribe/cancel', { order_id: order.id })); })}>{order.status === 'paid' ? 'Sinov to‘lovini qaytarish' : 'Sinovni bekor qilish'}</button>}
      {order && ['paid', 'cancelled', 'refunded'].includes(order.status) && history.settings.enabled && <button className="secondary" disabled={busy} onClick={restart}>Yangi sinov</button>}
      {!history.settings.enabled && <p className="muted">Yangi karta to‘lovlari o‘chirilgan.</p>}
      <p className="payme-data-note">Karta raqami va SMS kodi bevosita Payme’ga yuboriladi. Basirat ularni saqlamaydi. Karta egasi to‘lovni tasdiqlashi kerak.</p>
      <div className="payme-powered"><span>Powered by Payme</span><a href="https://cdn.payme.uz/terms/main.html" target="_blank" rel="noreferrer">Payme ofertasi</a></div>
      {!!history.orders.length && <details className="payme-history"><summary>Sinov to‘lovlari tarixi</summary><ol className="payment-history">{page.items.map(item => <li key={item.id}><strong>{messages[item.status] || 'Holati tekshirilmoqda'}</strong><small>{new Date(item.created_at).toLocaleString('uz-UZ')} · {item.amount_uzs.toLocaleString('uz-UZ')} so‘m</small><span className="payment-reference">{item.id}</span>{item.receipt_id && <small>Payme cheki: {item.receipt_id}</small>}{item.status === 'paid' && item.can_cancel && <button className="quiet" disabled={busy} onClick={() => void run(async () => { select(await post('/payme-subscribe/cancel', { order_id: item.id })); setStage('status'); })}>Sinov to‘lovini qaytarish</button>}</li>)}</ol><PageControls page={page.page} pages={page.pages} onChange={page.setPage} label="Karta to‘lovlari sahifalari" /></details>}
      {history.settings.support_url && <a className="payment-support" href={history.settings.support_url} target="_blank" rel="noreferrer">To‘lov bo‘yicha yordam<Icon name="help" size={17} /></a>}
    </>}
  </section>;
}
