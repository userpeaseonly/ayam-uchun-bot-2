import { priceLabel } from './pricing';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { api, post } from './api';
import { Alert, Icon, Loading, PageControls, usePagedList } from './ui';
import { cardDigits, expiryDigits, prepareCardVerification, sendCardCode, verifyCardCode, validCard, type PaymeConnection } from './payme-client';
import { checkoutIssue, refreshedCheckoutStage, type CheckoutStage } from './payme-checkout-state';
import './payments.css';
import './payme-card.css';

type Order = { environment: 'test' | 'live'; id: string; status: string; amount_uzs: number; created_at: number; receipt_id: string | null; issue: string | null; can_pay: boolean; can_cancel: boolean };
type History = { settings: { environment: 'test' | 'live'; endpoint: string; enabled: boolean; merchant_id: string | null; amount_uzs: number; terms_version: string; terms_text: string; support_url: string | null }; orders: Order[] };
const messages: Record<string, string> = { creating: 'Buyurtma tayyorlanmoqda', ready: 'Karta tasdig‘i kutilmoqda', pending: 'Payme tasdig‘i kutilmoqda', paid: 'To‘lov tasdiqlandi', cancelling: 'Bekor qilish tasdig‘i kutilmoqda', cancelled: 'Buyurtma bekor qilindi', refunded: 'To‘lov qaytarildi', expired: 'Buyurtma muddati tugadi', review: 'Buyurtmani yordam xizmati tekshirishi kerak' };
const activeStatuses = ['creating', 'ready', 'pending', 'cancelling', 'review', 'expired'];
const errorText = (error: unknown) => error instanceof Error ? error.message : 'So‘rov bajarilmadi.';
const newKey = () => crypto.randomUUID().replaceAll('-', '');

export function PaymeCardCheckout({ testHandle, onPaid }: { testHandle?: string; onPaid?(): void } = {}) {
  const purchase = Boolean(testHandle);
  const historyPath = '/payme-subscribe' + (testHandle ? '?test=' + encodeURIComponent(testHandle) : '');
  const paidCallback = useRef(onPaid); paidCallback.current = onPaid;
  const notified = useRef('');
  const [history, setHistory] = useState<History | null>(null);
  const [order, setOrder] = useState<Order | null>(null);
  const [stage, setStage] = useState<CheckoutStage>('card');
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
  const issue = checkoutIssue(order?.issue || null);
  const live = history?.settings.environment === 'live';
  const amount = order?.amount_uzs ?? history?.settings.amount_uzs ?? 1000;
  const amountText = priceLabel(amount);
  const connection = (): PaymeConnection => ({ ...history!.settings, merchant_id: history!.settings.merchant_id! });

  function select(item: Order | null) { selected.current = item?.id || null; setOrder(item); }
  function clearCard() { token.current = ''; setNumber(''); setExpire(''); setCode(''); setPhone(''); }
  async function refresh() {
    if (refreshing.current || working.current) return;
    const currentEpoch = epoch.current;
    refreshing.current = true;
    try {
      let data = await api<History>(historyPath);
      if (!alive.current || working.current || currentEpoch !== epoch.current) return;
      const pending = data.orders.find(item => item.environment === data.settings.environment && (['creating', 'pending', 'cancelling'].includes(item.status) || item.issue === 'provider_access_denied'));
      if (pending) {
        await post('/payme-subscribe/refresh', { order_id: pending.id });
        data = await api<History>(historyPath);
        if (!alive.current || working.current || currentEpoch !== epoch.current) return;
      }
      if (terms.current && terms.current !== data.settings.terms_version) {
        clearCard(); key.current = ''; selected.current = null; setOrder(null); setAccepted(false); setStage('card');
      }
      terms.current = data.settings.terms_version;
      setHistory(data);
      const current = data.orders.find(item => item.id === selected.current && item.environment === data.settings.environment) || data.orders.find(item => item.environment === data.settings.environment && (activeStatuses.includes(item.status) || (purchase && item.status === 'paid')));
      if (current) {
        select(current);
        if (purchase && current.environment === 'live' && current.status === 'paid' && notified.current !== current.id) { notified.current = current.id; paidCallback.current?.(); }
        if (!current.can_pay) { token.current = ''; setCode(''); }
        setStage(previous => refreshedCheckoutStage(previous, current.can_pay, Boolean(token.current)));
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
        request_key: key.current, accepted_terms: true, terms_version: history.settings.terms_version, ...(testHandle ? { test: testHandle } : {}),
      });
      if (!alive.current) return;
      select(item);
      if (!item.can_pay) { clearCard(); setStage('status'); return; }
      const verification = prepareCardVerification(connection(), number, expire);
      setNumber(''); setExpire('');
      const card = await verification;
      if (!alive.current) return;
      token.current = card.token;
      setPhone(card.phone); setStage('code'); setSmsWait(60);
    });
  }
  async function confirm(event: FormEvent) {
    event.preventDefault();
    if (!history?.settings.merchant_id || !order?.can_pay || !token.current || !/^\d{6}$/.test(code) || !accepted) return;
    await run(async () => {
      const otp = code; setCode('');
      const verified = await verifyCardCode(connection(), token.current, otp);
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
  return <section className="card payment-panel payme-card-panel" aria-label="Payme karta bilan to‘lov">
    <div className="payme-card-heading"><div><span className="eyebrow">{history ? live ? 'PAYME · HAQIQIY TO‘LOV' : 'PAYME · SANDBOX' : 'PAYME'}</span><h2>Karta bilan to‘lov</h2></div><img src="/payme.svg" alt="Payme" width="88" height="28" /></div>
    {history && <p><strong>{amountText}</strong> · {live ? 'bir martalik to‘lov' : 'haqiqiy pul yechilmaydi'}</p>}
    {error && <Alert>{error}<button className="quiet" disabled={busy} onClick={() => { setError(''); void refresh(); }}>Holatni tekshirish</button></Alert>}
    {!history ? !error && <Loading label="Payme yuklanmoqda…" /> : <>
      <p className="payme-sandbox-notice">{purchase ? live ? 'To‘lov tasdiqlangach shu test ochiladi.' : 'Sandbox sinovi. Haqiqiy testga kirish ochilmaydi.' : live ? 'Haqiqiy to‘lov. Bu tekshiruv test yoki obunani ochmaydi.' : 'Faqat sinov kartasi. Test yoki obuna ochilmaydi.'}</p>
      {order && <div className={'payme-order-state payment-' + order.status} role="status"><Icon name={issue ? 'help' : order.status === 'paid' || order.status === 'refunded' ? 'check' : 'file'} size={20} /><div><strong>{issue?.title || messages[order.status] || 'Payme holati tekshirilmoqda'}</strong><small>{order.environment === 'live' ? 'Haqiqiy to‘lov' : 'Sandbox'} · Buyurtma: {order.id}</small></div></div>}
      {issue && <Alert tone="warning">{issue.detail}<button className="quiet" disabled={busy} onClick={() => void refresh()}>Holatni tekshirish</button></Alert>}
      {(!order || order.can_pay) && stage === 'card' && history.settings.enabled && <form className="payme-card-form" onSubmit={event => void start(event)} autoComplete="off">
        <label>Karta raqami<input aria-label="Karta raqami" inputMode="numeric" autoComplete="off" value={number.replace(/(.{4})/g, '$1 ').trim()} onChange={event => setNumber(cardDigits(event.target.value))} placeholder="0000 0000 0000 0000" disabled={busy} required /></label>
        <label>Amal qilish muddati<input aria-label="Amal qilish muddati" className="payme-expiry" inputMode="numeric" autoComplete="off" value={expire.length > 2 ? expire.slice(0, 2) + '/' + expire.slice(2) : expire} onChange={event => setExpire(expiryDigits(event.target.value))} placeholder="OO/YY" disabled={busy} required /></label>
        <details className="payment-terms"><summary>{live ? 'To‘lov shartlari' : 'Sinov shartlari'}</summary><p>{history.settings.terms_text}</p></details>
        <label className="payment-consent"><input type="checkbox" checked={accepted} onChange={event => setAccepted(event.target.checked)} disabled={busy} /><span>{live ? `Kartadan ${amountText} yechilishiga roziman. Karta egasining ruxsati bor.` : 'Karta egasining ruxsati bor. Sinov shartlariga roziman.'}</span></label>
        <button className="full-width" disabled={busy || !accepted || !validCard(number, expire)}>{busy ? 'Payme bilan bog‘lanmoqda…' : 'SMS kodini olish'}<Icon name="send" size={17} /></button>
      </form>}
      {stage === 'code' && order?.can_pay && <form className="payme-card-form" onSubmit={event => void confirm(event)} autoComplete="off"><p>{phone || 'Karta egasining telefoniga'} yuborilgan SMS kodini kiriting.</p><label>SMS kodi<input aria-label="SMS kodi" autoFocus inputMode="numeric" autoComplete="one-time-code" value={code} onChange={event => setCode(event.target.value.replace(/\D/g, '').slice(0, 6))} placeholder="000000" disabled={busy} required /></label>
        <button className="full-width success-action" disabled={busy || !/^\d{6}$/.test(code)}>{busy ? 'Tasdiqlanmoqda…' : live ? `${amountText} to‘lash` : `${amountText} · Sinovni tasdiqlash`}</button>
        <div className="actions"><button type="button" className="quiet" disabled={busy || smsWait > 0} onClick={() => void run(async () => { setPhone(await sendCardCode(connection(), token.current)); setSmsWait(60); })}>{smsWait ? `Yangi kod · ${smsWait}s` : 'Kodni qayta yuborish'}</button><button type="button" className="quiet" disabled={busy} onClick={() => { clearCard(); setStage('card'); }}>Boshqa karta</button></div>
      </form>}
      {stage === 'status' && order?.can_pay && <button className="secondary full-width" disabled={busy} onClick={() => setStage('card')}>Kartani qayta kiritish</button>}
      {!issue && order && ['creating', 'pending', 'cancelling'].includes(order.status) && <p className="muted">Natija tekshirilmoqda. Qayta to‘lov boshlamang; bu oynani keyinroq ochsangiz ham holat saqlanadi.</p>}
      {order?.status === 'review' && <p className="muted">Qayta to‘lov boshlamang. Buyurtma raqami bilan yordamga yozing.</p>}
      {order?.can_cancel && <button className="quiet" disabled={busy} onClick={() => void run(async () => { clearCard(); setStage('status'); select(await post('/payme-subscribe/cancel', { order_id: order.id })); })}>{order.status === 'paid' ? 'To‘lovni qaytarish' : 'Buyurtmani bekor qilish'}</button>}
      {order && (purchase ? ['cancelled', 'refunded'] : ['paid', 'cancelled', 'refunded']).includes(order.status) && history.settings.enabled && <button className="secondary" disabled={busy} onClick={restart}>{purchase ? 'Qayta urinish' : 'Yangi tekshiruv'}</button>}
      {!history.settings.enabled && <p className="muted">Yangi karta to‘lovlari o‘chirilgan.</p>}
      <p className="payme-data-note">Karta raqami va SMS kodi bevosita Payme’ga yuboriladi. Basirat ularni saqlamaydi. Karta egasi to‘lovni tasdiqlashi kerak.</p>
      <div className="payme-powered"><span>Powered by Payme</span><a href="https://cdn.payme.uz/terms/main.html" target="_blank" rel="noreferrer">Payme ofertasi</a></div>
      {!!history.orders.length && <details className="payme-history"><summary>To‘lovlar tarixi</summary><ol className="payment-history">{page.items.map(item => <li key={item.id}><strong>{checkoutIssue(item.issue)?.title || messages[item.status] || 'Holati tekshirilmoqda'}</strong><small>{item.environment === 'live' ? 'Haqiqiy to‘lov' : 'Sandbox'} · {new Date(item.created_at).toLocaleString('uz-UZ')} · {item.amount_uzs.toLocaleString('uz-UZ')} so‘m</small><span className="payment-reference">{item.id}</span>{item.receipt_id && <small>Payme cheki: {item.receipt_id}</small>}{item.status === 'paid' && item.can_cancel && <button className="quiet" disabled={busy} onClick={() => void run(async () => { select(await post('/payme-subscribe/cancel', { order_id: item.id })); setStage('status'); })}>To‘lovni qaytarish</button>}</li>)}</ol><PageControls page={page.page} pages={page.pages} onChange={page.setPage} label="Karta to‘lovlari sahifalari" /></details>}
      {history.settings.support_url && <a className="payment-support" href={history.settings.support_url} target="_blank" rel="noreferrer">To‘lov bo‘yicha yordam<Icon name="help" size={17} /></a>}
    </>}
  </section>;
}
