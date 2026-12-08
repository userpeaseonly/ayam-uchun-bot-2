"""Server-side paid assessment boundary. Discovery never grants access."""
import config


def validate_price(value):
    from services.platform_service import PlatformError
    if type(value) is not int or not 0 <= value <= 100_000_000:
        raise PlatformError('Narx 0–100 000 000 oralig‘idagi butun so‘m bo‘lsin. 0 — bepul.')
    return value


def access_details(test, user_id):
    price = test.get('price_uzs', 0)
    allowed = price == 0 or test['created_by'] == user_id
    return dict(allowed=allowed, reason='free_launch' if price == 0 else 'owner' if allowed else 'payment_required',
                charging_enabled=price > 0, standard_price_uzs=price, currency='UZS',
                brand_publisher=test['created_by'] in config.ADMIN_IDS)


async def decision(db, test, user_id):
    from services.platform_service import one
    from services.stars_payments import scope
    result = access_details(test, user_id)
    if not result['allowed']:
        # Sandbox receipts never unlock a real assessment. Credentials/enable
        # flags may change without taking away an already settled live purchase.
        paid = await one(db, """SELECT id FROM payme_subscribe_orders WHERE test_id=? AND user_id=?
            AND bot_id=? AND purpose='test_purchase' AND environment='live'
            AND status='paid' AND receipt_state=4 AND pay_time>0 LIMIT 1""", (test['id'], user_id, scope()[0]))
        if paid:
            result.update(allowed=True, reason='purchased')
    return result


async def require_access(db, test, user_id):
    from services.platform_service import PlatformError
    if not test:
        raise PlatformError('Test topilmadi.', 404)
    result = await decision(db, test, user_id)
    if not result['allowed']:
        raise PlatformError('Testni boshlash uchun to‘lovni tasdiqlang.', 402)
    return result
