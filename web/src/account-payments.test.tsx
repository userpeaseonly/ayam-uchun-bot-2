import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, expect, it, vi } from 'vitest';
import { AccountPayments } from './account-payments';
import { PaymeCardCheckout } from './payme-card-checkout';

type Identity = Parameters<typeof AccountPayments>[0]['identity'];
const admin: Identity = { is_admin: true, session_audience: 'telegram', show_card_payments: true, show_payments: false, show_web_payments: false };
afterEach(() => vi.unstubAllGlobals());
function render(identity: Identity) {
  return renderToStaticMarkup(<AccountPayments identity={identity} stars={<p>Stars pilot</p>} cards={<PaymeCardCheckout />} invoices={<p>Legacy invoices</p>} />);
}

it('shows the Payme sandbox panel in the Telegram admin profile', () => {
  vi.stubGlobal('window', { Telegram: { WebApp: { initData: 'signed-fixture-data' } } });
  const html = render(admin);
  expect(html).toContain('To‘lovlar');
  expect(html).toContain('Karta bilan to‘lov');
  expect(html).toContain('PAYME');
  expect(html).not.toContain('haqiqiy pul yechilmaydi');
  expect(html).not.toContain('Legacy invoices');
});

it('shows the same card checkout to Telegram students without browser login or admin labels', () => {
  vi.stubGlobal('window', { Telegram: { WebApp: { initData: 'signed-student-fixture' } } });
  const html = render({ ...admin, is_admin: false });
  expect(html).toContain('Karta bilan to‘lov');
  expect(html).toContain('To‘lovlar');
  expect(html).not.toContain('Admin');
  expect(html).not.toContain('Legacy invoices');
  expect(render({ ...admin, is_admin: false, show_card_payments: false })).toBe('');
});

it('preserves standalone history and keeps disabled unused panels hidden', () => {
  expect(render({ ...admin, show_card_payments: false })).toBe('');
  const html = render({ ...admin, is_admin: false, session_audience: 'browser', show_web_payments: true });
  expect(html).toContain('Karta bilan to‘lov');
  expect(html).toContain('Legacy invoices');
});
