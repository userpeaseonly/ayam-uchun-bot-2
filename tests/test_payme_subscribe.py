"""Financial invariants of the isolated, one-time Subscribe sandbox pilot."""
import asyncio
import copy
import json
import uuid

import pytest
from aiohttp.test_utils import TestClient, TestServer

import config
from scripts.database.db import get_db_connection, init_db
from services import payme_subscribe as payme
from services.platform_service import PlatformError, one
from services.telegram_auth import make_session
from services.web_app import create_web_app

TOKEN = 'fixture_card_token_' + 'x' * 64
MERCHANT = 'a' * 24


class Sandbox:
    def __init__(self):
        self.receipts = {}
        self.calls = []
        self.verified = True
        self.pay_lost = False
        self.create_lost = False
        self.cancel_queued = False
        self.bad_receipt = None

    async def __call__(self, method, params):
        self.calls.append(method)
        await asyncio.sleep(0)  # Exercise concurrent requests and durable claims.
        if method == 'cards.check':
            return {'card': {'token': params['token'], 'verify': self.verified}}
        if method == 'receipts.create':
            receipt = {'_id': uuid.uuid4().hex[:24], 'merchant': {'_id': MERCHANT}, 'amount': params['amount'],
                       'description': params['description'], 'currency': 860, 'state': 0, 'pay_time': 0,
                       'account': [{'name': 'transaction', 'value': '123'}], 'card': None}
            self.receipts[receipt['_id']] = receipt
            if self.create_lost:
                raise payme.ProviderError()
            return {'receipt': copy.deepcopy(receipt)}
        if method == 'receipts.get_all':
            return copy.deepcopy(list(self.receipts.values()))
        receipt = self.receipts[params['id']]
        if method == 'receipts.pay':
            assert receipt['state'] == 0
            receipt.update(state=4, pay_time=payme.now_ms(), card={'number': 'do-not-store-provider-PAN'})
            if self.pay_lost:
                raise payme.ProviderError(-999)
        if method == 'receipts.cancel':
            receipt['state'] = 21 if self.cancel_queued else 50
        value = copy.deepcopy(receipt)
        if self.bad_receipt:
            value.update(self.bad_receipt)
        return {'receipt': value}


@pytest.fixture
async def sandbox(tmp_path, monkeypatch):
    for key, value in dict(DB_PATH=str(tmp_path / 'subscribe.sqlite3'), BOT_TOKEN='123456:fixture-only', ADMIN_IDS=[111],
            BROWSER_APP_URL='https://web.example', MINI_APP_URL='https://mini.example', PAYMENT_SUPPORT_USERNAME='ExampleSupport',
            PAYME_SUBSCRIBE_TEST_ENABLED=True, PAYME_SUBSCRIBE_TEST_MERCHANT_ID=MERCHANT,
            PAYME_SUBSCRIBE_TEST_KEY='server-test-key', WEB_TEST_PAYMENTS_ENABLED=False).items():
        monkeypatch.setattr(config, key, value)
    await init_db()
    provider = Sandbox()
    monkeypatch.setattr(payme, 'rpc', provider)
    return provider


async def create(key=None, user=111):
    return await payme.create_order(user, key or uuid.uuid4().hex, payme.TERMS_VERSION, True)


async def release_lease(order_id):
    async with get_db_connection() as db:
        await db.execute('UPDATE payme_subscribe_orders SET lease_until=0,next_check=0 WHERE id=?', (order_id,))
        await db.commit()


@pytest.mark.asyncio
async def test_pilot_requires_configuration_current_terms_and_never_uses_live(sandbox, monkeypatch):
    for key, value in [('PAYME_SUBSCRIBE_TEST_ENABLED', False), ('PAYME_SUBSCRIBE_TEST_KEY', ''),
                       ('PAYMENT_SUPPORT_USERNAME', '')]:
        with monkeypatch.context() as patch:
            patch.setattr(config, key, value)
            assert not payme.available(111)
            with pytest.raises(PlatformError):
                await create()
    monkeypatch.setattr(config, 'ADMIN_IDS', [])
    assert payme.available(111) and payme.available(222)
    assert not payme.available(0) and not payme.available(True)
    assert (await create(user=222))['status'] == 'ready'
    for version, accepted in [('old', True), (payme.TERMS_VERSION, 'true')]:
        with pytest.raises(PlatformError):
            await payme.create_order(111, uuid.uuid4().hex, version, accepted)
    monkeypatch.setattr(config, 'PAYME_ENVIRONMENT', 'live')
    monkeypatch.setattr(config, 'WEB_ALLOW_LIVE_TEST_PAYMENTS', True)
    assert (await create())['environment'] == 'test'
    assert payme.settings(111)['endpoint'] == 'https://checkout.test.paycom.uz/api'
    assert 'server-test-key' not in json.dumps(await payme.history(111))


@pytest.mark.asyncio
@pytest.mark.parametrize('user_id', [111, 222])
async def test_telegram_user_sandbox_needs_no_separate_browser_login(sandbox, monkeypatch, user_id):
    monkeypatch.setattr(config, 'BROWSER_APP_URL', '')
    client = TestClient(TestServer(create_web_app()))
    await client.start_server()
    try:
        client.session.cookie_jar.update_cookies({'ayam_session': make_session({'id': user_id, 'first_name': 'Tester'})})
        identity = await (await client.get('/api/me')).json()
        assert identity['session_audience'] == 'telegram' and identity['show_card_payments'] is True
        assert identity['is_admin'] is (user_id == 111)
        response = await client.post('/api/payme-subscribe/create', headers={'Origin': 'https://mini.example'}, json={
            'request_key': uuid.uuid4().hex, 'terms_version': payme.TERMS_VERSION, 'accepted_terms': True})
        assert response.status == 200 and (await response.json())['status'] == 'ready'
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_concurrent_creates_and_different_keys_share_one_unresolved_order(sandbox):
    result = await asyncio.gather(*(create() for _ in range(12)))
    assert len({order['id'] for order in result}) == 1
    assert sandbox.calls.count('receipts.create') == 1
    assert (await create())['id'] == result[0]['id']


@pytest.mark.asyncio
async def test_concurrent_payment_is_once_and_no_card_data_or_assessment_grant_is_saved(sandbox):
    order = await create()
    result = await asyncio.gather(*(payme.pay(111, order['id'], TOKEN) for _ in range(12)))
    assert sandbox.calls.count('receipts.pay') == 1
    assert (await payme.pay(111, order['id'], TOKEN))['status'] == 'paid'
    stored = await payme.owned_order(order['id'], 111)
    assert stored['amount'] == 100000 and stored['pay_attempted'] == 1
    assert stored['token_hash'] and TOKEN not in json.dumps(stored)
    assert 'do-not-store-provider-PAN' not in json.dumps(stored)
    assert all(order['amount_uzs'] == 1000 for order in result)
    async with get_db_connection() as db:
        assert (await one(db, 'SELECT COUNT(*) n FROM submissions'))['n'] == 0
        assert (await one(db, 'SELECT COUNT(*) n FROM payment_orders'))['n'] == 0


@pytest.mark.asyncio
async def test_unverified_card_and_cross_owner_are_rejected(sandbox):
    order = await create()
    sandbox.verified = False
    with pytest.raises(PlatformError):
        await payme.pay(111, order['id'], TOKEN)
    with pytest.raises(PlatformError) as error:
        await payme.cancel(222, order['id'])
    assert error.value.status == 404
    assert (await payme.history(222))['orders'] == []
    assert sandbox.calls.count('receipts.pay') == 0


@pytest.mark.asyncio
async def test_charge_with_lost_response_recovers_after_restart_without_replay(sandbox):
    order = await create()
    sandbox.pay_lost = True
    result = await payme.pay(111, order['id'], TOKEN)
    assert result['status'] == 'pending' and not result['can_pay']
    assert (await payme.pay(111, order['id'], TOKEN))['status'] == 'pending'
    await release_lease(order['id'])
    await payme.reconcile(order['id'])
    assert (await payme.owned_order(order['id'], 111))['status'] == 'paid'
    assert sandbox.calls.count('receipts.pay') == 1


@pytest.mark.asyncio
async def test_crash_before_debit_never_replays_and_must_cancel_before_new_order(sandbox):
    order = await create()
    # Simulate process death after the durable claim, before any network debit.
    async with get_db_connection() as db:
        await db.execute("UPDATE payme_subscribe_orders SET pay_attempted=1,status='pending',lease_until=0 WHERE id=?", (order['id'],))
        await db.commit()
    await payme.reconcile(order['id'])
    assert not payme.public_order(await payme.owned_order(order['id'], 111))['can_pay']
    assert (await create())['id'] == order['id']
    assert (await payme.cancel(111, order['id']))['status'] == 'cancelled'
    assert (await create())['id'] != order['id']
    assert 'receipts.pay' not in sandbox.calls


@pytest.mark.asyncio
async def test_lost_create_response_finds_exact_order_even_when_cashdesk_ignores_account(sandbox):
    sandbox.create_lost = True
    order = await create()
    assert order['status'] == 'creating'
    # Another merchant's receipt or another order must never be adopted.
    other = copy.deepcopy(next(iter(sandbox.receipts.values())))
    other['_id'], other['description'] = 'b' * 24, 'other-order'
    sandbox.receipts[other['_id']] = other
    await payme.reconcile(order['id'])
    recovered = await payme.owned_order(order['id'], 111)
    assert recovered['status'] == 'ready' and recovered['receipt_id'] != other['_id']
    assert sandbox.calls.count('receipts.create') == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('bad', [{'amount': 99999}, {'merchant': {'_id': 'b' * 24}}, {'currency': 840},
                                {'description': 'other-order'}, {'_id': 'b' * 24}, {'amount': True},
                                {'pay_time': 0}, {'state': 999}])
async def test_paid_flag_alone_is_not_success_without_full_receipt_binding(sandbox, bad):
    order = await create()
    sandbox.bad_receipt = bad
    result = await payme.pay(111, order['id'], TOKEN)
    assert result['status'] == 'review' and not result['can_pay']
    assert result['issue'] == 'receipt_mismatch'


@pytest.mark.asyncio
async def test_cancel_queued_is_not_reported_as_refunded_until_state_50(sandbox, monkeypatch):
    order = await create()
    await payme.pay(111, order['id'], TOKEN)
    sandbox.cancel_queued = True
    result = await payme.cancel(111, order['id'])
    assert result['status'] == 'cancelling' and result['receipt_state'] == 21
    receipt = next(iter(sandbox.receipts.values()))
    receipt['state'] = 50
    await payme.reconcile(order['id'])
    assert (await payme.cancel(111, order['id']))['status'] == 'refunded'
    assert sandbox.calls.count('receipts.cancel') == 1
    monkeypatch.setattr(config, 'PAYME_SUBSCRIBE_TEST_ENABLED', False)
    assert await payme.visible(111)
    assert (await payme.history(111))['orders'][0]['status'] == 'refunded'


@pytest.mark.asyncio
async def test_one_token_cannot_pay_two_different_orders(sandbox):
    order = await create()
    await payme.pay(111, order['id'], TOKEN)
    another = await create()
    with pytest.raises(PlatformError) as error:
        await payme.pay(111, another['id'], TOKEN)
    assert error.value.status == 409
    assert sandbox.calls.count('receipts.pay') == 1


@pytest.mark.asyncio
async def test_cancel_during_inflight_payment_waits_for_lease_and_recovers(sandbox):
    order = await create()
    async with get_db_connection() as db:
        await db.execute("UPDATE payme_subscribe_orders SET pay_attempted=1,status='pending',lease_until=? WHERE id=?", (payme.now_ms() + payme.LEASE, order['id']))
        await db.commit()
    assert (await payme.cancel(111, order['id']))['status'] == 'pending'
    assert 'receipts.cancel' not in sandbox.calls
    await release_lease(order['id'])
    await payme.reconcile(order['id'])
    assert (await payme.owned_order(order['id'], 111))['status'] == 'cancelled'


@pytest.mark.asyncio
@pytest.mark.parametrize('audience', ['telegram', 'browser'])
@pytest.mark.parametrize('user_id', [111, 222])
async def test_http_guards_and_public_configuration(sandbox, audience, user_id):
    client = TestClient(TestServer(create_web_app()))
    await client.start_server()
    try:
        assert (await client.get('/api/payme-subscribe')).status == 401
        client.session.cookie_jar.update_cookies({'ayam_session': make_session({'id': user_id, 'first_name': 'Tester'}, audience=audience)})
        assert (await client.get('/api/payme-subscribe')).status == 200
        identity = await (await client.get('/api/me')).json()
        assert identity['session_audience'] == audience and identity['show_card_payments'] is True
        if audience == 'telegram':
            assert (await client.get('/api/web-payments')).status == 403
        payload = {'request_key': uuid.uuid4().hex, 'terms_version': payme.TERMS_VERSION, 'accepted_terms': True}
        assert (await client.post('/api/payme-subscribe/create', json=payload, headers={'Origin': 'https://evil.example'})).status == 403
        assert (await client.post('/api/payme-subscribe/create', json={**payload, 'amount': 1})).status == 400
        response = await client.post('/api/payme-subscribe/create', json=payload, headers={'Origin': 'https://web.example'})
        assert response.status == 200
        order = await response.json()
        assert (await client.post('/api/payme-subscribe/pay', json={'order_id': order['id'], 'token': TOKEN, 'card': 'must-not-reach-provider'})).status == 400
        assert (await client.post('/api/payme-subscribe/pay', json={'order_id': order['id'], 'token': TOKEN})).status == 200
        data = await (await client.get('/api/payme-subscribe')).json()
        assert data['settings']['merchant_id'] == MERCHANT
        assert 'server-test-key' not in json.dumps(data) and TOKEN not in json.dumps(data)
        client.session.cookie_jar.update_cookies({'ayam_session': make_session({'id': 333, 'first_name': 'Other'}, audience=audience)})
        identity = await (await client.get('/api/me')).json()
        assert identity['show_card_payments'] is True
        assert (await (await client.get('/api/payme-subscribe')).json())['orders'] == []
        assert (await client.post('/api/payme-subscribe/pay', json={'order_id': order['id'], 'token': TOKEN})).status == 404
        assert (await client.post('/api/payme-subscribe/cancel', json={'order_id': order['id']})).status == 404
        assert (await client.post('/api/payme-subscribe/refresh', json={'order_id': order['id']})).status == 404
        # A non-admin can create/pay/refund their own order, without touching
        # another payer's receipt or gaining access to paid assessment content.
        response = await client.post('/api/payme-subscribe/create', json={**payload, 'request_key': uuid.uuid4().hex})
        assert response.status == 200
        other = await response.json()
        paid = await client.post('/api/payme-subscribe/pay', json={'order_id': other['id'], 'token': TOKEN + 'y'})
        assert paid.status == 200 and (await paid.json())['status'] == 'paid'
        refund = await client.post('/api/payme-subscribe/cancel', json={'order_id': other['id']})
        assert refund.status == 200 and (await refund.json())['status'] == 'refunded'
        assert (await payme.owned_order(order['id'], user_id))['status'] == 'paid'
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_disabled_student_pilot_keeps_history_and_refunds_but_rejects_new_payments(sandbox, monkeypatch):
    order = await create(user=222)
    await payme.pay(222, order['id'], TOKEN)
    monkeypatch.setattr(config, 'PAYME_SUBSCRIBE_TEST_ENABLED', False)
    assert await payme.visible(222)
    assert (await payme.history(222))['settings']['enabled'] is False
    with pytest.raises(PlatformError):
        await create(user=222)
    with pytest.raises(PlatformError):
        await payme.pay(222, order['id'], TOKEN)
    assert (await payme.cancel(222, order['id']))['status'] == 'refunded'
