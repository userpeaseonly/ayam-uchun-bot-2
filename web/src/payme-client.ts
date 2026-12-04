// Card details go directly to Payme. Never use api.ts, analytics, storage or
// merchant-server proxies here. The secret X-Auth key is backend-only.
export const PAYME_SANDBOX_URL = 'https://checkout.test.paycom.uz/api';
export const PAYME_LIVE_URL = 'https://checkout.paycom.uz/api';
export type PaymeConnection = { merchant_id: string; environment: 'test' | 'live'; endpoint: string };
export function paymentEndpoint(connection: PaymeConnection) {
  const endpoint = connection.environment === 'test' ? PAYME_SANDBOX_URL : connection.environment === 'live' ? PAYME_LIVE_URL : null;
  if (!endpoint || endpoint !== connection.endpoint || !/^[a-f0-9]{24}$/.test(connection.merchant_id)) throw new PaymeConnectionError();
  return endpoint;
}
export type PaymeCard = { token: string; verify: boolean };
export class PaymeConnectionError extends Error {
  constructor() { super('Payme bilan xavfsiz aloqa o‘rnatilmadi. Qayta urinib ko‘ring. Muammo davom etsa, yordamga yozing.'); }
}

export function cardDigits(value: string) { return value.replace(/\D/g, '').slice(0, 16); }
export function expiryDigits(value: string) { return value.replace(/\D/g, '').slice(0, 4); }
export function validCard(number: string, expire: string) {
  return /^\d{16}$/.test(number) && /^(0[1-9]|1[0-2])\d{2}$/.test(expire);
}

async function request<T>(connection: PaymeConnection, method: string, params: unknown): Promise<T> {
  const endpoint = paymentEndpoint(connection);
  const id = crypto.getRandomValues(new Uint32Array(1))[0] % 2147483647;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 20_000);
  try {
    let response: Response;
    try {
      response = await fetch(endpoint, {
        method: 'POST', mode: 'cors', credentials: 'omit', redirect: 'error', cache: 'no-store',
        signal: controller.signal, headers: { 'Content-Type': 'application/json', 'X-Auth': connection.merchant_id },
        body: JSON.stringify({ jsonrpc: '2.0', id, method, params }),
      });
    } catch { throw new PaymeConnectionError(); }
    if (!response.ok) throw new PaymeConnectionError();
    let data;
    try { data = await response.json(); } catch { throw new PaymeConnectionError(); }
    if (!data || data.id !== id) throw new PaymeConnectionError();
    // Provider messages can contain raw card details. Never echo or log them.
    if (data.error?.code === -32504) throw new Error('Payme so‘rovga ruxsat bermadi (-32504). Yordam xizmatiga murojaat qiling.');
    if (data.error) throw new Error(method === 'cards.verify'
      ? 'SMS kodi tasdiqlanmadi. Kodni tekshiring yoki yangi kod so‘rang.'
      : 'Payme kartani tasdiqlay olmadi. Ma’lumotlarni va SMS xizmati yoqilganini tekshiring.');
    if (!data.result || typeof data.result !== 'object') throw new PaymeConnectionError();
    return data.result as T;
  } finally { clearTimeout(timer); }
}

function checkedCard(card: PaymeCard | undefined) {
  if (!card || typeof card.token !== 'string' || !/^[A-Za-z0-9+/=_-]{32,4096}$/.test(card.token)
      || typeof card.verify !== 'boolean') throw new PaymeConnectionError();
  return { token: card.token, verify: card.verify };
}

export async function tokenizeCard(connection: PaymeConnection, number: string, expire: string) {
  if (!validCard(number, expire)) throw new Error('Karta raqami va amal qilish muddatini tekshiring.');
  const result = await request<{ card: PaymeCard }>(connection, 'cards.create', { card: { number, expire }, save: false });
  return checkedCard(result.card);
}

export async function sendCardCode(connection: PaymeConnection, token: string) {
  const result = await request<{ sent: boolean; phone: string }>(connection, 'cards.get_verify_code', { token });
  if (result.sent !== true) throw new Error('SMS kodi yuborilmadi. Qayta urinib ko‘ring.');
  // Display only an already masked phone; don't echo malformed provider text.
  return typeof result.phone === 'string' && /^[+\d* ()-]{4,24}$/.test(result.phone) && result.phone.includes('*') ? result.phone : 'Karta egasining telefoniga';
}

export async function prepareCardVerification(connection: PaymeConnection, number: string, expire: string) {
  const card = await tokenizeCard(connection, number, expire);
  const phone = await sendCardCode(connection, card.token);
  // The UI may enter the code stage only after Payme confirms SMS was sent.
  return { token: card.token, phone };
}

export async function verifyCardCode(connection: PaymeConnection, token: string, code: string) {
  const result = await request<{ card: PaymeCard }>(connection, 'cards.verify', { token, code });
  const card = checkedCard(result.card);
  if (!card.verify) throw new Error('SMS kodini tekshiring.');
  return card.token;
}
