export type CheckoutStage = 'card' | 'code' | 'status';

// A background receipt recovery should reopen the card form. An SMS already
// requested in this tab must survive polling while its token is still in memory.
export function refreshedCheckoutStage(stage: CheckoutStage, canPay: boolean, hasToken: boolean): CheckoutStage {
  if (!canPay) return 'status';
  return stage === 'code' && hasToken ? 'code' : 'card';
}

export function checkoutIssue(issue: string | null) {
  if (issue === 'provider_access_denied') return {
    title: 'Payme to‘lovi vaqtincha ishlamayapti',
    detail: 'Payme so‘rovga ruxsat bermadi (-32504). Bu karta yoki SMS kodi xatosi emas. Yordam xizmatiga murojaat qiling.',
  };
  if (issue === 'status_unavailable') return {
    title: 'Payme holatini tekshirib bo‘lmadi',
    detail: 'Aloqa tiklangach, holat qayta tekshiriladi. Qayta to‘lov boshlamang.',
  };
  return null;
}
