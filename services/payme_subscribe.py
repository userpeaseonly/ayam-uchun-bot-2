"""One-time Payme Subscribe payments for test access and integration checks. Never stores card details or tokens.

Every debit is claimed durably before sending it and is sent at most once.
Unknown outcomes are reconciled by receipt ID, never by replaying receipts.pay.
The receipt description binds the opaque order ID even for cash desks which
strip unknown account fields (including Payme's shared sample test cash desk).
"""
import asyncio
import hashlib
import json
import logging
import re
import sqlite3
import uuid

import aiohttp

import config
from scripts.database.db import get_db_connection
from services.platform_service import PlatformError, one, rows
from services.stars_payments import scope, support_url
from services.web_payments import now_ms

logger = logging.getLogger(__name__)
ENDPOINTS = {'test': 'https://checkout.test.paycom.uz/api', 'live': 'https://checkout.paycom.uz/api'}
AMOUNT = 100000  # 1,000 UZS, integer tiyin. No client-supplied amounts.
TTL = 15 * 60 * 1000
LEASE = 90_000
TERMS_VERSION = 'payme-subscribe-sandbox-v1'
TERMS_TEXT = ('Bu 1 000 so‘mlik sandbox sinovi: haqiqiy pul yechilmaydi. '
              'Test, balans yoki obuna berilmaydi. Faqat sinov kartasidan foydalaning. '
              'Karta egasi to‘lovni o‘zi tasdiqlashi yoki sizga ruxsat berishi kerak. '
              'Karta saqlanmaydi, avtomatik to‘lov yoqilmaydi.')
LIVE_TERMS_VERSION = 'payme-subscribe-live-check-v1'
LIVE_TERMS_TEXT = ('Bu to‘lov tizimini tekshirish uchun bir martalik 1 000 so‘mlik haqiqiy to‘lov. '
                   'Kartadan 1 000 so‘m yechiladi. Test, balans yoki obuna berilmaydi. '
                   'Karta egasining ruxsati zarur. Karta saqlanmaydi, avtomatik to‘lov yoqilmaydi. '
                   'To‘lov tasdiqlangach, shu oynada qaytarishni so‘rashingiz mumkin. '
                   'Qaytarish holati Payme tasdig‘i bilan ko‘rsatiladi.')
ACTIVE = ('creating', 'ready', 'pending', 'cancelling', 'review')
ACCESS_DENIED = 'provider_access_denied'
ACCESS_MESSAGE = 'Payme to‘lovi vaqtincha ishlamayapti. Yordam xizmatiga murojaat qiling (Payme -32504).'


class ProviderError(Exception):
    """Deliberately excludes raw Payme messages/responses (may contain PII)."""
    def __init__(self, code=None):
        super().__init__('Payme request did not complete')
        self.code = code


def environment():
    value = config.PAYME_SUBSCRIBE_ENVIRONMENT
    if value not in ENDPOINTS:
        raise PlatformError('PAYME_SUBSCRIBE_ENVIRONMENT test yoki live bo‘lishi kerak.', 503)
    return value


def credentials(env=None):
    env = environment() if env is None else env
    if env not in ENDPOINTS:
        raise PlatformError('Payme muhiti noto‘g‘ri.', 503)
    merchant, secret = ((config.PAYME_SUBSCRIBE_TEST_MERCHANT_ID, config.PAYME_SUBSCRIBE_TEST_KEY) if env == 'test'
                        else (config.PAYME_SUBSCRIBE_MERCHANT_ID, config.PAYME_SUBSCRIBE_KEY))
    if not re.fullmatch(r'[a-f0-9]{24}', merchant) or not secret or secret.startswith('your_'):
        raise PlatformError('Payme Subscribe kassasi sozlanmagan.', 503)
    return merchant, secret


def can_handle(order):
    try:
        return order['merchant'] == credentials(order['environment'])[0]
    except PlatformError:
        return False


def available(user_id):
    try:
        credentials()
        enabled = config.PAYME_SUBSCRIBE_TEST_ENABLED if environment() == 'test' else config.PAYME_SUBSCRIBE_LIVE_ENABLED
        return bool(enabled and type(user_id) is int and user_id > 0 and support_url())
    except PlatformError:
        return False


def require_enabled(user_id):
    if not available(user_id):
        raise PlatformError('Karta bilan sinov to‘lovi hozir yoqilmagan.', 403)


def settings(user_id):
    env = environment()
    enabled = available(user_id)
    return {'enabled': enabled, 'environment': env, 'amount_uzs': AMOUNT // 100,
            'merchant_id': credentials()[0] if enabled else None, 'endpoint': ENDPOINTS[env],
            'terms_version': TERMS_VERSION if env == 'test' else LIVE_TERMS_VERSION,
            'terms_text': TERMS_TEXT if env == 'test' else LIVE_TERMS_TEXT, 'support_url': support_url()}


async def rpc(method, params, *, env=None):
    env = environment() if env is None else env
    merchant, secret = credentials(env)
    request_id = uuid.uuid4().int % (2 ** 31)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
            async with session.post(ENDPOINTS[env], allow_redirects=False,
                    headers={'X-Auth': f'{merchant}:{secret}', 'Cache-Control': 'no-store'},
                    json={'jsonrpc': '2.0', 'id': request_id, 'method': method, 'params': params}) as response:
                raw = bytearray()
                async for chunk in response.content.iter_chunked(8192):
                    raw.extend(chunk)
                    if len(raw) > 128 * 1024:
                        raise ProviderError()
                if response.status != 200:
                    raise ProviderError()
                data = json.loads(raw)
        if not isinstance(data, dict) or data.get('id') != request_id:
            raise ProviderError()
        if data.get('error'):
            error = data['error']
            raise ProviderError(error.get('code') if isinstance(error, dict) else None)
        result = data.get('result')
        if not isinstance(result, list if method == 'receipts.get_all' else dict):
            raise ProviderError()
        return result
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, UnicodeError):
        raise ProviderError() from None


def description(order):
    return ('Basirat sandbox order: ' if order['environment'] == 'test' else 'Basirat live order: ') + order['id']


def valid_receipt(order, receipt):
    # Payme receipts.get may include an unmasked PAN. Inspect only the binding
    # fields here; never persist, log or return any raw provider payload.
    return (isinstance(receipt, dict)
            and isinstance(receipt.get('_id'), str) and bool(re.fullmatch(r'[a-f0-9]{24}', receipt['_id']))
            and (not order['receipt_id'] or receipt['_id'] == order['receipt_id'])
            and isinstance(receipt.get('merchant'), dict) and receipt['merchant'].get('_id') == order['merchant']
            and type(receipt.get('amount')) is int and receipt['amount'] == order['amount']
            and receipt.get('currency') == 860 and type(receipt.get('currency')) is int
            and receipt.get('description') == description(order)
            and type(receipt.get('state')) is int and receipt['state'] in (0, 1, 2, 3, 4, 5, 6, 20, 21, 30, 50)
            and type(receipt.get('pay_time')) is int and receipt['pay_time'] >= 0
            and (receipt['state'] != 4 or receipt['pay_time'] > 0))


def public_order(order):
    status = order['status']
    if status == 'ready' and order['expires_at'] <= now_ms():
        status = 'expired'
    return {**{k: order[k] for k in ('id', 'created_at', 'expires_at', 'receipt_id', 'receipt_state', 'issue')},
            'status': status, 'amount_uzs': order['amount'] // 100, 'environment': order['environment'],
            'can_pay': status == 'ready' and not order['pay_attempted'] and not order['cancel_requested']
                       and order['issue'] != ACCESS_DENIED
                       and can_handle(order) and order['environment'] == environment() and available(order['user_id']),
            'purpose': order['purpose'], 'test_id': order.get('test_id'),
            'can_cancel': (order['purpose'] == 'integration_test' or not order['pay_attempted']) and order['status'] in ('ready', 'pending', 'paid', 'creating') and not order['cancel_requested']
                          and can_handle(order)}


async def owned_order(order_id, user_id):
    if not isinstance(order_id, str) or not re.fullmatch(r'[a-f0-9]{32}', order_id):
        raise PlatformError('Buyurtma topilmadi.', 404)
    async with get_db_connection() as db:
        order = await one(db, 'SELECT * FROM payme_subscribe_orders WHERE id=? AND user_id=? AND bot_id=?',
                          (order_id, user_id, scope()[0]))
    if not order:
        raise PlatformError('Buyurtma topilmadi.', 404)
    return order


async def visible(user_id):
    if available(user_id):
        return True
    async with get_db_connection() as db:
        return bool(await one(db, 'SELECT id FROM payme_subscribe_orders WHERE user_id=? AND bot_id=? LIMIT 1', (user_id, scope()[0])))


async def history(user_id, test=None):
    async with get_db_connection() as db:
        orders = await rows(db, '''SELECT * FROM payme_subscribe_orders WHERE user_id=? AND bot_id=?
            AND (test_id=? OR (? IS NULL AND purpose='integration_test')) ORDER BY created_at DESC LIMIT 30''',
                            (user_id, scope()[0], test['id'] if test else None, test['id'] if test else None))
    return {'settings': purchase_settings(user_id, test) if test else settings(user_id), 'orders': [public_order(order) for order in orders]}


def purchase_settings(user_id, test):
    result = settings(user_id)
    price = test['price_uzs']
    result.update(amount_uzs=price, terms_version=f"test-purchase-v1:{test['id']}:{price}:{environment()}",
                  terms_text=f"Ushbu testga kirish uchun bir martalik {price:,} so‘m. Karta egasining ruxsati zarur. "
                  "Karta saqlanmaydi, avtomatik to‘lov yoqilmaydi. To‘lov bo‘yicha yordamga murojaat qiling.")
    return result


async def create_order(user_id, request_key, terms_version, accepted, test_id=None):
    require_enabled(user_id)
    if not isinstance(request_key, str) or not re.fullmatch(r'[a-f0-9]{32}', request_key):
        raise PlatformError('So‘rov raqami noto‘g‘ri.')
    env = environment()
    merchant, _ = credentials()
    current = now_ms()
    async with get_db_connection() as db:
        await db.execute('BEGIN IMMEDIATE')
        test = await one(db, 'SELECT * FROM tests WHERE id=?', (test_id,)) if test_id is not None else None
        if test_id is not None:
            from services.access_policy import decision
            if not test or not test['document_json'] or test['status'] != 'active':
                raise PlatformError('Test hozir javob qabul qilmayapti.', 409)
            if (await decision(db, test, user_id))['allowed']:
                raise PlatformError('Bu test siz uchun allaqachon ochiq.', 409)
        version = (purchase_settings(user_id, test) if test else settings(user_id))['terms_version']
        if accepted is not True or terms_version != version:
            raise PlatformError('Test narxi yoki to‘lov shartlari o‘zgargan. Sahifani yangilang.', 409)
        amount = test['price_uzs'] * 100 if test else AMOUNT
        purpose = 'test_purchase' if test else 'integration_test'
        order = await one(db, '''SELECT * FROM payme_subscribe_orders WHERE user_id=? AND bot_id=?
            AND merchant=? AND environment=? AND request_key=?''', (user_id, scope()[0], merchant, env, request_key))
        if order and (order['test_id'] != test_id or order['purpose'] != purpose):
            raise PlatformError('So‘rov boshqa to‘lov uchun ishlatilgan.', 409)
        if not order:
            # One unresolved checkout per payer; includes unknown/crashed attempts.
            order = await one(db, '''SELECT * FROM payme_subscribe_orders WHERE user_id=? AND bot_id=?
                AND merchant=? AND environment=? AND (test_id=? OR (? IS NULL AND purpose='integration_test')) AND (status IN ('creating','ready','pending','cancelling','review') OR (purpose='test_purchase' AND status='paid')) ORDER BY created_at DESC LIMIT 1''',
                (user_id, scope()[0], merchant, env, test_id, test_id))
        new = not order
        if new:
            order_id = uuid.uuid4().hex
            await db.execute('''INSERT INTO payme_subscribe_orders
                (id,user_id,bot_id,merchant,environment,request_key,amount,status,terms_version,accepted_at,created_at,expires_at,lease_until,purpose,test_id)
                VALUES (?,?,?,?,?,?,?,'creating',?,?,?,?,?,?,?)''',
                (order_id, user_id, scope()[0], merchant, env, request_key, amount, version, current, current, current + TTL, current + LEASE, purpose, test_id))
            order = await one(db, 'SELECT * FROM payme_subscribe_orders WHERE id=?', (order_id,))
        await db.commit()
    if new:
        try:
            result = await rpc('receipts.create', {'amount': order['amount'], 'account': {'order_id': order['id']}, 'description': description(order)}, env=order['environment'])
            await apply_receipt(order, result.get('receipt'))
        except ProviderError as error:
            # Lost create response: do not create another receipt. Recovery scans
            # a bounded time window for the exact opaque order description.
            await provider_failure(order['id'], error, 'create_unknown')
    return public_order(await owned_order(order['id'], user_id))


async def defer(order_id, issue):
    async with get_db_connection() as db:
        await db.execute('UPDATE payme_subscribe_orders SET issue=?,lease_until=0,next_check=? WHERE id=?',
                         (issue, now_ms() + (60_000 if issue == ACCESS_DENIED else 10_000), order_id))
        await db.commit()


async def provider_failure(order_id, error, fallback):
    # Keep the receipt/debit state intact even when authorization fails during
    # recovery. Only the numeric, documented error is safe to surface/log.
    issue = ACCESS_DENIED if error.code == -32504 else fallback
    if issue == ACCESS_DENIED:
        logger.warning('Payme Subscribe access denied (-32504); check terminal permissions')
    await defer(order_id, issue)


async def apply_receipt(order, receipt):
    async with get_db_connection() as db:
        await db.execute('BEGIN IMMEDIATE')
        current = await one(db, 'SELECT * FROM payme_subscribe_orders WHERE id=?', (order['id'],))
        if not valid_receipt(current, receipt):
            await db.execute("UPDATE payme_subscribe_orders SET status='review',issue='receipt_mismatch',lease_until=0 WHERE id=?", (order['id'],))
        else:
            state = receipt['state']
            status = ('refunded' if max(current['pay_time'], receipt['pay_time']) else 'cancelled') if state == 50 else (
                'paid' if state == 4 else 'ready' if state == 0 and not current['pay_attempted'] else 'pending')
            if current['cancel_requested'] and state != 50:
                status = 'cancelling'
            # A terminal cancellation must not be undone by a stale response.
            if current['receipt_state'] == 50:
                await db.commit()
                return
            await db.execute('''UPDATE payme_subscribe_orders SET receipt_id=?,receipt_state=?,status=?,pay_time=?,
                issue=NULL,lease_until=0,next_check=? WHERE id=?''',
                (receipt['_id'], state, status, max(current['pay_time'], receipt['pay_time']),
                 now_ms() + (3_600_000 if status == 'paid' else 10_000), order['id']))
        await db.commit()


async def pay(user_id, order_id, token):
    require_enabled(user_id)
    order = await owned_order(order_id, user_id)
    if order['environment'] != environment() or not can_handle(order):
        raise PlatformError('Bu buyurtmaning Payme muhiti yoki kassasi o‘zgargan.', 409)
    version = purchase_settings(user_id, {'id': order['test_id'], 'price_uzs': order['amount'] // 100})['terms_version'] if order['purpose'] == 'test_purchase' else settings(user_id)['terms_version']
    if order['terms_version'] != version:
        raise PlatformError('Bu buyurtmaning to‘lov shartlari eskirgan.', 409)
    if order['pay_attempted'] or order['status'] != 'ready':
        return public_order(order)  # Lost response/double click cannot debit twice.
    if order['issue'] == ACCESS_DENIED:
        raise PlatformError(ACCESS_MESSAGE, 503)
    if order['expires_at'] <= now_ms() or order['cancel_requested']:
        raise PlatformError('Buyurtma muddati tugagan yoki bekor qilinmoqda.', 409)
    if not isinstance(token, str) or not 32 <= len(token) <= 4096 or not re.fullmatch(r'[A-Za-z0-9+/=_-]+', token):
        raise PlatformError('Karta tasdig‘i noto‘g‘ri.')
    try:
        result = await rpc('cards.check', {'token': token}, env=order['environment'])
    except ProviderError as error:
        if error.code == -32504:
            await provider_failure(order_id, error, 'status_unavailable')
            raise PlatformError(ACCESS_MESSAGE, 503) from None
        raise PlatformError('Karta tasdig‘ini tekshirib bo‘lmadi. Qayta urinib ko‘ring.', 503) from None
    card = result.get('card', {})
    if not isinstance(card, dict) or card.get('verify') is not True or card.get('token') != token:
        raise PlatformError('Kartani SMS kodi bilan tasdiqlang.')
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    try:
        async with get_db_connection() as db:
            await db.execute('BEGIN IMMEDIATE')
            if order['purpose'] == 'test_purchase':
                test = await one(db, 'SELECT * FROM tests WHERE id=?', (order['test_id'],))
                if not test or test['status'] != 'active':
                    raise PlatformError('Test yakunlangan. To‘lov olinmadi.', 409)
            cursor = await db.execute('''UPDATE payme_subscribe_orders SET pay_attempted=1,token_hash=?,status='pending',lease_until=?,issue=NULL
                WHERE id=? AND status='ready' AND pay_attempted=0 AND cancel_requested=0 AND expires_at>? AND lease_until<=?''',
                (token_hash, now_ms() + LEASE, order_id, now_ms(), now_ms()))
            claimed = cursor.rowcount == 1
            await db.commit()
    except sqlite3.IntegrityError:
        raise PlatformError('Bu karta tasdig‘i boshqa buyurtmada ishlatilgan. Kartani qayta kiriting.', 409) from None
    if claimed:
        try:
            result = await rpc('receipts.pay', {'id': order['receipt_id'], 'token': token}, env=order['environment'])
            await apply_receipt(order, result.get('receipt'))
        except ProviderError as error:
            # Even an explicit provider error may follow a debit. Reconcile by
            # receipt ID and never reset pay_attempted or replay this request.
            await provider_failure(order_id, error, 'pay_unknown')
    return public_order(await owned_order(order_id, user_id))


async def cancel(user_id, order_id):
    order = await owned_order(order_id, user_id)
    if not can_handle(order):
        raise PlatformError('Bu buyurtmaning Payme kassasi o‘zgargan.', 409)
    if order['purpose'] == 'test_purchase' and order['pay_attempted']:
        raise PlatformError('Test to‘lovi bo‘yicha yordam xizmatiga murojaat qiling.', 409)
    if order['status'] in ('cancelled', 'refunded', 'review'):
        return public_order(order)
    async with get_db_connection() as db:
        await db.execute("UPDATE payme_subscribe_orders SET cancel_requested=1,next_check=0 WHERE id=?", (order_id,))
        await db.commit()
    await reconcile(order_id)
    return public_order(await owned_order(order_id, user_id))


async def reconcile(order_id):
    async with get_db_connection() as db:
        await db.execute('BEGIN IMMEDIATE')
        order = await one(db, 'SELECT * FROM payme_subscribe_orders WHERE id=? AND bot_id=?', (order_id, scope()[0]))
        if not order or not can_handle(order) or order['status'] in ('cancelled', 'refunded', 'review') or order['lease_until'] > now_ms():
            await db.commit()
            return
        await db.execute('UPDATE payme_subscribe_orders SET lease_until=? WHERE id=?', (now_ms() + LEASE, order_id))
        await db.commit()
    try:
        if not order['receipt_id']:
            # Never replay creation. Search all pages in a bounded creation window;
            # sample sandbox is shared, so don't assume the first page is ours.
            matches = []
            for offset in range(0, 500, 50):
                result = await rpc('receipts.get_all', {'count': 50, 'offset': offset,
                    'from': order['created_at'] - 60_000, 'to': order['created_at'] + LEASE + 60_000}, env=order['environment'])
                if not isinstance(result, list):
                    raise ProviderError()
                matches.extend(receipt for receipt in result if valid_receipt(order, receipt))
                if len(result) < 50:
                    break
            else:
                await mark_review(order_id, 'receipt_search_limit')
                return
            if len(matches) != 1:
                # Absence isn't proof a timed-out create never happened.
                if len(matches) > 1 or now_ms() > order['created_at'] + 5 * 60_000:
                    await mark_review(order_id, 'receipt_search_ambiguous')
                else:
                    await defer(order_id, 'create_unknown')
                return
            receipt = matches[0]
        else:
            result = await rpc('receipts.get', {'id': order['receipt_id']}, env=order['environment'])
            receipt = result.get('receipt')
        if not valid_receipt(order, receipt):
            await apply_receipt(order, receipt)
            return
        if (order['cancel_requested'] or order['expires_at'] <= now_ms() and not order['pay_attempted']) and receipt['state'] in (0, 4):
            async with get_db_connection() as db:
                await db.execute('UPDATE payme_subscribe_orders SET cancel_requested=1 WHERE id=?', (order_id,))
                await db.commit()
            result = await rpc('receipts.cancel', {'id': receipt['_id']}, env=order['environment'])
            receipt = result.get('receipt')
        await apply_receipt(order, receipt)
    except ProviderError as error:
        await provider_failure(order_id, error, 'status_unavailable')


async def mark_review(order_id, issue):
    async with get_db_connection() as db:
        await db.execute("UPDATE payme_subscribe_orders SET status='review',issue=?,lease_until=0 WHERE id=?", (issue, order_id))
        await db.commit()


async def worker():
    while True:
        try:
            for env in ENDPOINTS:
                try:
                    merchant, _ = credentials(env)
                except PlatformError:
                    continue
                async with get_db_connection() as db:
                    pending = await rows(db, '''SELECT id FROM payme_subscribe_orders WHERE bot_id=? AND merchant=? AND environment=?
                        AND status IN ('creating','ready','pending','cancelling','paid') AND next_check<=? AND lease_until<=?
                        ORDER BY next_check LIMIT 10''', (scope()[0], merchant, env, now_ms(), now_ms()))
                for order in pending:
                    await reconcile(order['id'])
        except PlatformError:
            pass  # Disabled/unconfigured installations need no merchant secrets.
        except Exception as error:
            logger.warning('Payme Subscribe recovery deferred (%s)', type(error).__name__)
        await asyncio.sleep(10)
