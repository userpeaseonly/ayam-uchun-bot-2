import { afterEach, expect, it, vi } from 'vitest';
import { cardDigits, expiryDigits, validCard, tokenizeCard, sendCardCode, prepareCardVerification, verifyCardCode, PAYME_SANDBOX_URL, PAYME_LIVE_URL, type PaymeConnection } from './payme-client';

const merchant: PaymeConnection = { merchant_id: 'a'.repeat(24), environment: 'test', endpoint: PAYME_SANDBOX_URL };
const token = 'test_token_' + 'x'.repeat(64);
const replies = (result: unknown) => vi.fn(async (_url: string, options: RequestInit) => {
  const request = JSON.parse(options.body as string);
  return new Response(JSON.stringify({ id: request.id, result }), { status: 200 });
});
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

it('sends the card only to Payme with a single-use token and public merchant ID', async () => {
  const fetch = replies({ card: { token, verify: false } });
  vi.stubGlobal('fetch', fetch);
  expect(await tokenizeCard(merchant, '8600495473316478', '0399')).toEqual({ token, verify: false });
  const [url, options] = fetch.mock.calls[0];
  expect(url).toBe(PAYME_SANDBOX_URL);
  expect(options.credentials).toBe('omit');
  expect(options.redirect).toBe('error');
  expect(options.headers).toEqual({ 'Content-Type': 'application/json', 'X-Auth': merchant.merchant_id });
  expect(JSON.parse(options.body as string)).toMatchObject({ method: 'cards.create', params: { card: { number: '8600495473316478', expire: '0399' }, save: false } });
});

it('uses the production endpoint and public ID only when the server explicitly selects live', async () => {
  const fetch = replies({ card: { token, verify: false } });
  vi.stubGlobal('fetch', fetch);
  const live: PaymeConnection = { merchant_id: 'b'.repeat(24), environment: 'live', endpoint: PAYME_LIVE_URL };
  await tokenizeCard(live, '8600495473316478', '0399');
  expect(fetch.mock.calls[0][0]).toBe(PAYME_LIVE_URL);
  expect(fetch.mock.calls[0][1].headers).toEqual({ 'Content-Type': 'application/json', 'X-Auth': live.merchant_id });
});

it('rejects mismatched modes, arbitrary endpoints and redirects before sending card data', async () => {
  const fetch = vi.fn(); vi.stubGlobal('fetch', fetch);
  for (const connection of [
    { ...merchant, endpoint: PAYME_LIVE_URL },
    { ...merchant, environment: 'live' as const },
    { ...merchant, endpoint: 'https://example.com/api' },
  ]) await expect(tokenizeCard(connection, '8600495473316478', '0399')).rejects.toThrow();
  expect(fetch).not.toHaveBeenCalled();
});

it('sends SMS verification only to Payme and returns the verified token', async () => {
  const fetch = replies({ card: { token, verify: true } });
  vi.stubGlobal('fetch', fetch);
  expect(await verifyCardCode(merchant, token, '666666')).toBe(token);
  expect(fetch.mock.calls[0][0]).toBe(PAYME_SANDBOX_URL);
  expect(JSON.parse(fetch.mock.calls[0][1].body as string)).toMatchObject({ method: 'cards.verify', params: { token, code: '666666' } });
});

it('shows only masked phone data from the provider', async () => {
  vi.stubGlobal('fetch', replies({ sent: true, phone: '+998 90 *** 45 67' }));
  expect(await sendCardCode(merchant, token)).toBe('+998 90 *** 45 67');
  vi.stubGlobal('fetch', replies({ sent: true, phone: '+998901234567' }));
  expect(await sendCardCode(merchant, token)).toBe('Karta egasining telefoniga');
});

it('never displays raw provider errors containing card details', async () => {
  vi.stubGlobal('fetch', vi.fn(async (_url, options) => new Response(JSON.stringify({
    id: JSON.parse(options.body).id, error: { code: -1, message: 'secret-card-and-phone-data' },
  }))));
  await expect(verifyCardCode(merchant, token, '000000')).rejects.toThrow('SMS kodi tasdiqlanmadi.');
  await expect(tokenizeCard(merchant, '8600495473316478', '0399')).rejects.not.toThrow('secret-card-and-phone-data');
});

it('reports CORS/network failure without falling back to our backend', async () => {
  const fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
  vi.stubGlobal('fetch', fetch);
  await expect(tokenizeCard(merchant, '8600495473316478', '0399')).rejects.toThrow('Payme bilan xavfsiz aloqa');
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch.mock.calls[0][0]).toBe(PAYME_SANDBOX_URL);
});

it('does not enter SMS verification when sending the code fails', async () => {
  const methods: string[] = [];
  vi.stubGlobal('fetch', vi.fn(async (_url, options) => {
    const request = JSON.parse(options.body);
    methods.push(request.method);
    return new Response(JSON.stringify({ id: request.id, result: request.method === 'cards.create'
      ? { card: { token, verify: false } } : { sent: false } }));
  }));
  await expect(prepareCardVerification(merchant, '8600495473316478', '0399')).rejects.toThrow('SMS kodi yuborilmadi');
  expect(methods).toEqual(['cards.create', 'cards.get_verify_code']);
});

it('returns a verification session only after SMS delivery is confirmed', async () => {
  vi.stubGlobal('fetch', vi.fn(async (_url, options) => {
    const request = JSON.parse(options.body);
    return new Response(JSON.stringify({ id: request.id, result: request.method === 'cards.create'
      ? { card: { token, verify: false } } : { sent: true, phone: '+998 ** *** 45 67' } }));
  }));
  expect(await prepareCardVerification(merchant, '8600495473316478', '0399')).toEqual({ token, phone: '+998 ** *** 45 67' });
});

it('reports access denial as a provider setup problem without echoing raw messages', async () => {
  vi.stubGlobal('fetch', vi.fn(async (_url, options) => new Response(JSON.stringify({
    id: JSON.parse(options.body).id, error: { code: -32504, message: 'private-provider-data' },
  }))));
  await expect(prepareCardVerification(merchant, '8600495473316478', '0399')).rejects.toThrow('Payme so‘rovga ruxsat bermadi (-32504)');
});

it('bounds requests and does not retry an aborted request automatically', async () => {
  vi.useFakeTimers();
  const fetch = vi.fn((_url, options) => new Promise((_resolve, reject) => options.signal.addEventListener('abort', () => reject(new Error('aborted')))));
  vi.stubGlobal('fetch', fetch);
  const pending = expect(tokenizeCard(merchant, '8600495473316478', '0399')).rejects.toThrow('Payme bilan xavfsiz aloqa');
  await vi.advanceTimersByTimeAsync(20_000);
  await pending;
  expect(fetch).toHaveBeenCalledTimes(1);
});

it('validates input and refuses malformed merchant IDs before making any request', async () => {
  const fetch = vi.fn(); vi.stubGlobal('fetch', fetch);
  expect(cardDigits('8600 4954 7331 6478')).toBe('8600495473316478');
  expect(expiryDigits('03/99')).toBe('0399');
  expect(validCard('8600495473316478', '1399')).toBe(false);
  await expect(tokenizeCard(merchant, 'bad', '0399')).rejects.toThrow();
  await expect(tokenizeCard({ ...merchant, merchant_id: 'merchant:secret' }, '8600495473316478', '0399')).rejects.toThrow();
  expect(fetch).not.toHaveBeenCalled();
});
