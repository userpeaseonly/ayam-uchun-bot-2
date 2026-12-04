import { expect, it } from 'vitest';
import { checkoutIssue, refreshedCheckoutStage } from './payme-checkout-state';

it('returns to card entry when a lost receipt creation recovers', () => {
  expect(refreshedCheckoutStage('card', false, false)).toBe('status');
  expect(refreshedCheckoutStage('status', true, false)).toBe('card');
});

it('keeps SMS entry during polling only while its in-memory token is available', () => {
  expect(refreshedCheckoutStage('code', true, true)).toBe('code');
  expect(refreshedCheckoutStage('code', true, false)).toBe('card');
  expect(refreshedCheckoutStage('code', false, true)).toBe('status');
});

it('distinguishes provider permission failures from delayed outcomes', () => {
  expect(checkoutIssue('provider_access_denied')?.detail).toContain('-32504');
  expect(checkoutIssue('status_unavailable')?.detail).toContain('Qayta to‘lov boshlamang');
  expect(checkoutIssue('pay_unknown')).toBeNull();
  expect(checkoutIssue(null)).toBeNull();
});
