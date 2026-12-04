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
REAL_RPC = payme.rpc


class Sandbox:
    def __init__(self):
        self.receipts = {}
        self.calls = []
        self.routes = []
        self.verified = True
        self.pay_lost = False
        self.create_lost = False
        self.cancel_queued = False
        self.bad_receipt = None

    async def __call__(self, method, params, *, env=None):
        env = env or payme.environment()
        self.routes.append((env, method))
        self.calls.append(method)
        await asyncio.sleep(0)  # Exercise concurrent requests and durable claims.
        if method == 'cards.check':
            return {'card': {'token': params['token'], 'verify': self.verified}}
        if method == 'receipts.create':
            receipt = {'_id': uuid.uuid4().hex[:24], 'merchant': {'_id': payme.credentials(env)[0]}, '_environment': env, 'amount': params['amount'],
                       'description': params['description'], 'currency': 860, 'state': 0, 'pay_time': 0,
                       'account': [{'name': 'transaction', 'value': '123'}], 'card': None}
            self.receipts[receipt['_id']] = receipt
            if self.create_lost:
                raise payme.ProviderError()
            return {'receipt': copy.deepcopy(receipt)}
        if method == 'receipts.get_all':
            return copy.deepcopy([receipt for receipt in self.receipts.values() if receipt['_environment'] == env])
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
            PAYME_SUBSCRIBE_ENVIRONMENT='test', PAYME_SUBSCRIBE_LIVE_ENABLED=False,
            PAYME_SUBSCRIBE_MERCHANT_ID='', PAYME_SUBSCRIBE_KEY='', PAYME_SUBSCRIBE_TEST_ENABLED=True, PAYME_SUBSCRIBE_TEST_MERCHANT_ID=MERCHANT,
            PAYME_SUBSCRIBE_TEST_KEY='server-test-key', WEB_TEST_PAYMENTS_ENABLED=False).items():
        monkeypatch.setattr(config, key, value)
    await init_db()
    provider = Sandbox()
    monkeypatch.setattr(payme, 'rpc', provider)
    return provider


async def create(key=None, user=111):
    return await payme.create_order(user, key or uuid.uuid4().hex, payme.settings(user)['terms_version'], True)


async def release_lease(order_id):
    async with get_db_connection() as db:
        await db.execute('UPDATE payme_subscribe_orders SET lease_until=0,next_check=0 WHERE id=?', (order_id,))
        await db.commit()


def live_mode(monkeypatch):
    monkeypatch.setattr(config, 'PAYME_SUBSCRIBE_ENVIRONMENT', 'live')
    monkeypatch.setattr(config, 'PAYME_SUBSCRIBE_LIVE_ENABLED', True)
    # Same merchant deliberately exercises environment isolation independently
    # of merchant ID differences between real terminals.
    monkeypatch.setattr(config, 'PAYME_SUBSCRIBE_MERCHANT_ID', MERCHANT)
    monkeypatch.setattr(config, 'PAYME_SUBSCRIBE_KEY', 'server-live-key')


@pytest.mark.asyncio
async def test_live_requires_own_enable_flag_credentials_and_real_money_consent(sandbox, monkeypatch):
    monkeypatch.setattr(config, 'PAYME_SUBSCRIBE_ENVIRONMENT', 'live')
    assert not payme.available(111)
    with pytest.raises(PlatformError):
        await create()
    live_mode(monkeypatch)
    for key, value in [('PAYME_SUBSCRIBE_LIVE_ENABLED', False), ('PAYME_SUBSCRIBE_KEY', ''),
                       ('PAYME_SUBSCRIBE_MERCHANT_ID', '')]:
        with monkeypatch.context() as patch:
            patch.setattr(config, key, value)
            assert not payme.available(111)  # Never falls back to configured test keys.
    with pytest.raises(PlatformError):
        await payme.create_order(111, uuid.uuid4().hex, payme.TERMS_VERSION, True)
    settings = payme.settings(111)
    assert settings['environment'] == 'live' and settings['endpoint'] == payme.ENDPOINTS['live']
    assert settings['terms_version'] == payme.LIVE_TERMS_VERSION
    assert 'haqiqiy to‘lov' in settings['terms_text'] and '1 000 so‘m yechiladi' in settings['terms_text']
    monkeypatch.setattr(config, 'PAYME_SUBSCRIBE_TEST_ENABLED', False)
    order = await create()
    assert order['environment'] == 'live' and order['can_pay']
    assert (await payme.owned_order(order['id'], 111))['terms_version'] == payme.LIVE_TERMS_VERSION
    assert 'server-live-key' not in json.dumps(await payme.history(111))
    monkeypatch.setattr(config, 'PAYME_SUBSCRIBE_ENVIRONMENT', 'production-typo')
    assert not payme.available(111)
    with pytest.raises(PlatformError):
        await create()


@pytest.mark.asyncio
async def test_mode_switch_isolates_orders_request_keys_tokens_and_refunds(sandbox, monkeypatch):
    request_key = uuid.uuid4().hex
    test_order = await create(request_key)
    await payme.pay(111, test_order['id'], TOKEN)
    live_mode(monkeypatch)
    live_order = await create(request_key)
    assert live_order['id'] != test_order['id']
    before = len(sandbox.calls)
    with pytest.raises(PlatformError, match='muhiti'):
        await payme.pay(111, test_order['id'], TOKEN)
    assert len(sandbox.calls) == before
    # Tokens/receipt identities are scoped by environment; concurrent live
    # requests still claim only one actual debit.
    await asyncio.gather(*(payme.pay(111, live_order['id'], TOKEN) for _ in range(8)))
    assert sandbox.routes.count(('live', 'receipts.pay')) == 1
    assert (await payme.cancel(111, test_order['id']))['status'] == 'refunded'
    assert sandbox.routes[-1] == ('test', 'receipts.cancel')
    monkeypatch.setattr(config, 'PAYME_SUBSCRIBE_LIVE_ENABLED', False)
    assert (await payme.cancel(111, live_order['id']))['status'] == 'refunded'
    assert sandbox.routes[-1] == ('live', 'receipts.cancel')
    assert {order['environment'] for order in (await payme.history(111))['orders']} == {'test', 'live'}


@pytest.mark.asyncio
async def test_unknown_live_debit_recovers_in_live_after_switching_back_to_test(sandbox, monkeypatch):
    live_mode(monkeypatch)
    order = await create()
    sandbox.pay_lost = True
    assert (await payme.pay(111, order['id'], TOKEN))['status'] == 'pending'
    monkeypatch.setattr(config, 'PAYME_SUBSCRIBE_ENVIRONMENT', 'test')
    await release_lease(order['id'])
    await payme.reconcile(order['id'])
    assert sandbox.routes[-1] == ('live', 'receipts.get')
    assert (await payme.owned_order(order['id'], 111))['status'] == 'paid'
    assert sandbox.routes.count(('live', 'receipts.pay')) == 1


@pytest.mark.asyncio
async def test_real_transport_uses_only_the_selected_environment_key_and_endpoint(sandbox, monkeypatch):
    live_mode(monkeypatch)
    calls = []

    class Response:
        status = 200

        def __init__(self, request_id):
            self.content = self
            self.request_id = request_id

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def iter_chunked(self, size):
            yield json.dumps({'id': self.request_id, 'result': {'receipt': {}}}).encode()

    class Session:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        def post(self, url, **kwargs):
            calls.append((url, kwargs['headers']['X-Auth'], kwargs['allow_redirects']))
            return Response(kwargs['json']['id'])

    monkeypatch.setattr(payme.aiohttp, 'ClientSession', Session)
    await REAL_RPC('receipts.get', {'id': 'b' * 24})
    await REAL_RPC('receipts.get', {'id': 'b' * 24}, env='test')
    assert calls == [(payme.ENDPOINTS['live'], MERCHANT + ':server-live-key', False),
                     (payme.ENDPOINTS['test'], MERCHANT + ':server-test-key', False)]


@pytest.mark.asyncio
async def test_v13_migration_preserves_existing_sandbox_receipts_and_claims(sandbox, monkeypatch, tmp_path):
    from scripts.database import migrations
    monkeypatch.setattr(config, 'DB_PATH', str(tmp_path / 'v12.sqlite3'))
    with monkeypatch.context() as patch:
        patch.setattr(migrations, 'MIGRATIONS', migrations.MIGRATIONS[:12])
        await init_db()
        order = await create()
        await payme.pay(111, order['id'], TOKEN)
        previous = await payme.owned_order(order['id'], 111)
    await init_db()
    assert await payme.owned_order(order['id'], 111) == previous
    live_mode(monkeypatch)
    new = await create(previous['request_key'])
    assert new['id'] != previous['id']
    # Even identical provider IDs in the two environments cannot collide.
    async with get_db_connection() as db:
        await db.execute('UPDATE payme_subscribe_orders SET receipt_id=? WHERE id=?', (previous['receipt_id'], new['id']))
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
async def test_create_permission_error_is_visible_and_does_not_replay_creation(sandbox, monkeypatch, caplog):
    async def denied(method, params, *, env=None):
        sandbox.calls.append(method)
        raise payme.ProviderError(-32504)

    monkeypatch.setattr(payme, 'rpc', denied)
    order = await create()
    assert order['issue'] == payme.ACCESS_DENIED and not order['can_pay']
    stored = await payme.owned_order(order['id'], 111)
    assert stored['next_check'] >= payme.now_ms() + 59_000
    assert not stored['pay_attempted'] and stored['receipt_id'] is None
    assert (await create())['id'] == order['id']
    await release_lease(order['id'])
    await payme.reconcile(order['id'])
    assert (await payme.history(111))['orders'][0]['issue'] == payme.ACCESS_DENIED
    assert sandbox.calls == ['receipts.create', 'receipts.get_all']
    assert '-32504' in caplog.text and 'server-test-key' not in caplog.text


@pytest.mark.asyncio
async def test_permission_error_during_unknown_receipt_recovery_can_recover_without_recreating(sandbox, monkeypatch):
    sandbox.create_lost = True
    order = await create()

    async def denied(method, params, *, env=None):
        raise payme.ProviderError(-32504)

    with monkeypatch.context() as patch:
        patch.setattr(payme, 'rpc', denied)
        await payme.reconcile(order['id'])
        stored = await payme.owned_order(order['id'], 111)
        assert stored['status'] == 'creating' and stored['issue'] == payme.ACCESS_DENIED
        assert not stored['pay_attempted'] and stored['receipt_id'] is None
    await release_lease(order['id'])
    await payme.reconcile(order['id'])
    recovered = payme.public_order(await payme.owned_order(order['id'], 111))
    assert recovered['status'] == 'ready' and recovered['issue'] is None and recovered['can_pay']
    assert sandbox.calls.count('receipts.create') == 1


@pytest.mark.asyncio
async def test_permission_failure_after_unknown_debit_never_enables_another_charge(sandbox, monkeypatch):
    order = await create()
    sandbox.pay_lost = True
    await payme.pay(111, order['id'], TOKEN)

    async def denied(method, params, *, env=None):
        raise payme.ProviderError(-32504)

    with monkeypatch.context() as patch:
        patch.setattr(payme, 'rpc', denied)
        await payme.reconcile(order['id'])
        blocked = await payme.pay(111, order['id'], TOKEN)
        assert blocked['issue'] == payme.ACCESS_DENIED and not blocked['can_pay']
        assert blocked['status'] == 'pending'
        assert (await create())['id'] == order['id']
    await release_lease(order['id'])
    await payme.reconcile(order['id'])
    stored = await payme.owned_order(order['id'], 111)
    assert stored['status'] == 'paid' and stored['issue'] is None and stored['pay_attempted'] == 1
    assert sandbox.calls.count('receipts.pay') == 1


@pytest.mark.asyncio
async def test_card_check_permission_denial_blocks_payment_until_receipt_recovery(sandbox, monkeypatch):
    order = await create()

    async def denied(method, params, *, env=None):
        raise payme.ProviderError(-32504)

    with monkeypatch.context() as patch:
        patch.setattr(payme, 'rpc', denied)
        for _ in range(2):
            with pytest.raises(PlatformError, match='-32504') as error:
                await payme.pay(111, order['id'], TOKEN)
            assert error.value.status == 503
        stored = await payme.owned_order(order['id'], 111)
        assert not stored['pay_attempted'] and not payme.public_order(stored)['can_pay']
    await release_lease(order['id'])
    await payme.reconcile(order['id'])
    assert (await payme.pay(111, order['id'], TOKEN))['status'] == 'paid'
    assert sandbox.calls.count('receipts.pay') == 1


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
