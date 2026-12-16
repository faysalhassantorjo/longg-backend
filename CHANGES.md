# Changes Applied — Architecture Review Fixes

Companion to `ARCHITECTURE_REVIEW.md`. Everything below was implemented and
verified against the dev SQLite DB (`manage.py check` clean; cart → checkout →
order → stock → order-detail flows smoke-tested end to end).

---

## Security fixes

| Issue | Fix |
|---|---|
| Order details publicly accessible by `order_id` | `OrderDetailAPIView.get_object()` now requires ownership: authenticated `order.user` match **or** guest `session_key` match; otherwise 404. Verified: owner session → 200, other session → 404. (`apps/order/views.py`) |
| `session_key` leaked in cart API | Removed `session_key` from `CartSerializer` fields. Verified absent from responses. (`apps/cart/serializers.py`) |
| No rate limiting | Added scoped throttles: `login` 10/min, `register` 5/hour, `checkout` 10/hour, `cart` 60/min via new `ResilientScopedRateThrottle` (`apps/core/throttling.py`) which **fails open** if the cache backend is down. Applied to login/register/add-to-cart/checkout. |
| Duplicate orders on double-submit | Checkout now fetches the cart with `select_for_update()` inside the transaction; second submit sees `status='used'` → "cart is empty". Verified: 1 order created, second request 400. (`apps/order/views.py`) |

## Checkout / business-logic fixes

- **Real stock enforcement**: size rows are now locked with `select_for_update()`
  during validation and decremented without the old `max(0, …)` clamp — stock
  cannot silently oversell. Variant stock updates use queryset `.update()`;
  `in_stock` flags and storefront cache invalidation are applied **once per
  product** instead of per line item (removes a signal storm).
- **DeliveryCharge table is now live**: checkout looks up `DeliveryCharge` by
  resolved location; hardcoded 80/120 only remains as fallback.
- **Add-on price integrity**: new `CartItemAddOn.price_at_addition` snapshot;
  checkout rejects on add-on price drift (same rule as variants) and snapshots
  the price into `OrderItemAddOn`.
- **Payment fields**: `Order.payment_method` (`cod` default, choices incl.
  bkash/sslcommerz/card) and `Order.payment_status` (`unpaid` default).
  Checkout accepts optional `payment_method`; exposed in `OrderSerializer`.
- **Status transition validation**: `Order.ALLOWED_TRANSITIONS` enforced in
  `Order.save()` *before* persisting — e.g. `pending → delivered` is rejected
  (verified), `pending → confirmed` works and writes history. Admin actions
  report per-order failures via `message_user`; a new `OrderAdminForm` gives
  proper form errors on manual status edits; the dashboard status API returns
  400 on invalid transitions.
- **MIN_ORDER_VALUE enforced in `save()`** for all paths, not just checkout
  (verified: 90 ৳ order → 400).
- **`order_id` is now `unique=True`.**

## Cart fixes

- **Guest→user merge no longer loses add-ons**: guest add-ons are moved to the
  matching user line (deduplicated by addon+size, exact dupes hard-deleted).
- **Quantity cap merge** still caps at 10 per line but no longer drops items.
- **Unique constraint** `uniq_cart_item_line` on
  `(cart, product_variant, selected_size, customization_note)` prevents
  duplicate lines from concurrent adds; `selected_size`/`customization_note`
  now default to `''` and are normalized everywhere (data migration
  `cart/0003` converts existing NULLs).
- **Add-on dedupe**: submitting the same add-on twice in one request no longer
  double-charges.
- **Expiry enforced**: `get_active_cart()` and checkout retire expired carts
  (`status='expired'`) instead of serving them.
- **Cleanup task actually cleans**: `cleanup_expired_and_used_carts` now
  `hard_delete()`s expired/used/soft-deleted carts (DB cascade removes items),
  and is scheduled in `CELERY_BEAT_SCHEDULE` (daily 03:00).

## Email/notification fixes

- **Removed the duplicate email path**: `apps/order/signals.py` (synchronous
  `pre_save` SMTP call on `→confirmed`) deleted; `apps/order/utils.py` split
  into `apps/order/services/email.py` + `discord.py`.
- Single confirmation email via Celery task at order creation; Discord embed
  now includes payment method.
- **Created the missing template** `templates/order/email/order_confirmation.html`
  (both old template paths were dead — `E:\templates` had no order templates).

## Performance fixes

- `ProductVariant.has_sizes` no longer ignores the prefetch cache; checkout and
  cart querysets prefetch `sizes`/`discount` → N+1 removed.
- `ProductVariantSize.save()/delete()` no longer double-sync stock — the
  `post_save/post_delete` signal is the single sync mechanism.
- `ProfileAPIView` `total_spent` now uses a SQL `Sum/Coalesce/NullIf`
  aggregate instead of loading all orders into Python; dropped the unused
  prefetch.
- Analytics `get_redis_client()` returns a shared pooled client instead of a
  new connection pool per event.

## Reorganization

- Staff order endpoints moved `apps/dashboard/order_views.py` →
  **`apps/order/staff_views.py`** (order bounded context owns its admin API;
  URL paths unchanged).
- `WriteOrderReviewAPIView` moved `apps/user_auth/views.py` →
  **`apps/review/views.py`** (URL path unchanged: `/api/v1/auth/reviews/write/<id>/`).
- `apps/core/throttling.py` added for the fail-open throttle.

## Redis is now optional (per your request)

- `USE_REDIS` env flag (default **off**). Without it:
  - `CACHES` → `LocMemCache` (Django's built-in local memory cache — no server
    needed; swap to `memcached`/`redis` later by changing the backend).
  - `CHANNEL_LAYERS` → `InMemoryChannelLayer`.
  - `core/cache.get_redis_client()` and `analytics/tracking.get_redis_client()`
    return `None` immediately — no connection attempts, no retry stalls.
  - `dashboard/services.py` Redis client stays `None` → live DB queries.
  - `CELERY_TASK_ALWAYS_EAGER` defaults to **true** → `.delay()` tasks run
    synchronously (Discord/email skip gracefully when unconfigured).
- To enable Redis later (Docker): set `USE_REDIS=true` + `REDIS_HOST`/`REDIS_PORT`.
  Celery eager mode can be turned off with `CELERY_TASK_ALWAYS_EAGER=false`.

## Migrations created

- `cart/0002` — `price_at_addition`, `''` defaults, `uniq_cart_item_line`
- `cart/0003` — data migration NULL → `''`
- `order/0002` — `payment_method`, `payment_status`, `order_id` unique,
  `product_size` length 10 → 50

## Intentionally deferred (need your input)

- **`USE_TZ=False`** — flipping to `True` requires auditing existing naive
  datetimes in the DB; do it as a dedicated migration task.
- **`Order.items_count`** counts line items, not units — left as-is to avoid
  breaking the frontend; rename/compute `Sum('quantity')` if desired.
- **Cart lazy-creation** — carts are still created on first GET (bot traffic
  writes rows); acceptable for now.
- **Stock reservation** between checkout and delivery — real inventory
  reservation is a larger feature; current lock-at-checkout prevents oversell
  at order time.
- **`WriteOrderReviewAPIView` lookup** still uses numeric order `id` (URL is
  `<int:order_id>`); standardizing on the public `order_id` string would change
  the API contract — flag if you want it changed.
- **CKEditor 4 deprecation warning** (pre-existing, unrelated).
