import type { ReactNode } from 'react';
import { Icon } from './ui';

type PaymentIdentity = {
  is_admin: boolean;
  session_audience: 'telegram' | 'browser';
  show_payments: boolean;
  show_card_payments: boolean;
  show_web_payments: boolean;
};

// The Payme sandbox is available to every signed-in Mini App user. Older
// merchant invoices retain their separate browser-only contract.
export function AccountPayments({ identity, stars, cards, invoices }: {
  identity: PaymentIdentity; stars: ReactNode; cards: ReactNode; invoices: ReactNode;
}) {
  const showCards = identity.show_card_payments;
  const showInvoices = identity.session_audience === 'browser' && identity.show_web_payments;
  if (!identity.show_payments && !showCards && !showInvoices) return null;
  return <details className="card account-payments">
    <summary><span><Icon name="spark" size={18} />Sinov to‘lovlari</span><span className="muted">{showCards ? 'Sandbox' : 'Admin'}</span><Icon name="chevron" size={16} /></summary>
    {identity.show_payments && stars}
    {showCards && cards}
    {showInvoices && invoices}
  </details>;
}
