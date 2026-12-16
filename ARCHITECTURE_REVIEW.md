# Backend Architecture & Business-Logic Review

Scope: `apps/cart`, `apps/order`, `apps/products`, `apps/user_auth`, `apps/review`, `apps/dashboard`, `apps/analytics`, `apps/core`, `config/`.

## Verdict

The modular-monolith layout is a **reasonable choice** for this project. Each bounded context (cart, order, products, review, analytics) is a separate Django app with the conventional `models / serializers / views / urls` split, cross-app imports are explicit, and the checkout path is wrapped in `transaction.atomic()` with `select_for_update` on variants. For a single-shop COD store, this is a solid foundation — it does not need microservices.

That said, there are **real correctness and security issues** in the cart → checkout → order pipeline, plus a few architectural smells. Details below, ordered by severity.

---

## 1. Critical / High-severity issues

### 1.1 Guest order details are publicly accessible (PII leak)
`OrderDetailAPIView` has **no permission class** and resolves orders by the public `order_id` (`secrets.token_hex(6)` → 12 hex chars). Anyone who learns or guesses an order ID can retrieve the customer's name, phone, full address, items, and totals.

- `apps/order/views.py` — `OrderDetailAPIView.get_object()` (lines ~257–272)
- `apps/order/urls.py` — `path('<str:order_id>/', ...)`

**Fix:** require `IsAuthenticated` and verify `order.user == request.user`, or for guests verify `order.session_key == request.session.session_key`. Alternatively issue a signed/unguessable lookup token (e.g., `order.uuid` only, which is already a fallback — drop the `order_id` path for anonymous users).

### 1.2 Duplicate orders possible under concurrent checkout (no idempotency)
`CheckoutAPIView` reads the active cart with a plain `.filter(...).first()` — no row lock, no uniqueness guard on the cart→order transition. Two simultaneous requests (double-click, retry, two tabs) can both see `status='active'`, both pass stock checks, and both create orders while deducting stock twice.

- `apps/order/views.py` — `CheckoutAPIView.post()` (lines ~53–68, cart fetch; ~210–211, `cart.status = 'used'`)

**Fix:** lock the cart row inside the transaction:

```python
cart = Cart.objects.select_for_update().filter(..., status='active').first()
```

The second request then blocks until the first commits, sees `status='used'`, and returns "cart is empty/used". Optionally also accept an `Idempotency-Key` header.

### 1.3 Silent overselling: `max(0, stock - qty)` clamps instead of failing
In the stock-deduction loop, stock is decremented with `max(0, ...)`, which silently floors at zero. Combined with the fact that **size rows are not locked during the availability check** (only variants are `select_for_update`'d; `variant.sizes.filter(...)` reads happen on unlocked rows), two checkouts can both pass the check and both "succeed", leaving `stock=0` while two orders exist.

- `apps/order/views.py` lines ~198–208
- `apps/order/models.py` lines ~132–154 (same pattern on cancel/reinstate)

**Fix:** lock size rows during the check phase too (`select_for_update` on the `sizes` queryset, or `select_for_update(of=('self',))`), and use `F('stock') - quantity` with a `stock__gte` guard in `update()` so the DB enforces non-negativity; raise/rollback on failure instead of clamping.

### 1.4 `session_key` exposed in API responses
`CartSerializer` includes `session_key` in `fields`. The session key is a session credential — returning it to the client (and to anyone who can read the response) is a session-hijacking risk and is unnecessary.

- `apps/cart/serializers.py` line ~38

**Fix:** remove `session_key` (and probably `user`) from the serialized output; the client doesn't need them.

### 1.5 Two competing "order confirmation" email paths
- `apps/order/signals.py`: a `pre_save` signal sends `send_order_confirmation_email()` **synchronously inside `order.save()`** whenever status transitions *to* `confirmed`.
- `apps/order/views.py` + `tasks.py`: checkout dispatches `send_order_confirmation_email_task` (Celery) immediately at order creation (status `pending`).

Result: customers receive **two different confirmation emails** (different subjects/templates — `order/order_confirmation_email.html` vs `order/email/order_confirmation.html`), the signal path blocks the request thread on SMTP, and re-confirming an order sends duplicates. The signal's guard `if not instance.uuid` never triggers for new orders (uuid always has a default), so correctness relies on a DB lookup inside `pre_save`.

**Fix:** pick one path. Recommended: keep the Celery task, trigger it from an explicit service function on the `pending → confirmed` transition (or on order creation if that's the intended semantic), delete `signals.py`, and send status-change emails (confirmed/shipped/delivered) as separate templated tasks.

---

## 2. Business-logic issues in cart & checkout

### 2.1 Guest-cart merge silently loses add-ons and caps quantity
`Cart.merge_guest_cart()` merges by `(variant, size, note)` but **ignores add-ons**: if the user already has the same variant+size+note in their cart, the guest line (with its add-ons) is deleted and only quantity is added — the guest's add-on selections vanish. Also `min(existing.quantity + item.quantity, 10)` silently truncates at 10 with no signal to the user.

- `apps/cart/models.py` lines ~83–118

**Fix:** include the add-on set in the merge key, or merge add-ons explicitly; surface the cap (e.g., return merged/skipped info) rather than silently dropping.

### 2.2 No uniqueness constraint on cart lines → duplicate rows under concurrent adds
`AddItemToCartAPIView` does check-then-create. Two concurrent "add" requests can both find no `existing_item` and insert two `CartItem` rows for the same variant/size/note.

- `apps/cart/views.py` lines ~83–125; `CartItem` Meta has only a plain index (`apps/cart/models.py` ~198–202)

**Fix:** add a `UniqueConstraint` on `(cart, product_variant, selected_size, customization_note)`. Note Postgres treats `NULL`s as distinct, so normalize empty values to `''` (or use two partial constraints for null/non-null) for the constraint to actually fire. Then wrap add-to-cart in `transaction.atomic()` + `get_or_create`/`update_or_create`.

### 2.3 Cart expiry is never enforced, and the cleanup task is never scheduled
- `Cart.is_expired()` exists but `get_active_cart()` never checks it — an "expired" cart is still served as active.
- `cleanup_expired_and_used_carts` (`apps/cart/tasks.py`) is **not in `CELERY_BEAT_SCHEDULE`** (`config/settings.py` lines ~224–229 only schedules analytics sync), so it never runs.
- Even if scheduled, `Cart.objects.filter(...).delete()` hits `SoftDeleteQuerySet.delete()` → rows are soft-deleted, never actually removed (see 2.5).

**Fix:** check `is_expired()` in `get_active_cart` (treat expired as absent and create a fresh cart), add the beat entry, and use `hard_delete()`/`all_objects` semantics if the goal is real cleanup.

### 2.4 Add-on prices are not snapshotted or drift-checked
Variants get `unit_price_at_addition` and checkout rejects on price drift (>0.01). Add-ons have **no equivalent**: `CartItemAddOn` stores no price, and checkout copies `cart_addon.addon.price` live. An add-on price change between add-to-cart and checkout is charged silently. `addon_size` is also stored but never affects price — either implement size-based add-on pricing or drop the field.

- `apps/cart/models.py` `CartItemAddOn` (~229–242); `apps/order/views.py` lines ~167–174

**Fix:** add `price_at_addition` to `CartItemAddOn`, validate drift at checkout like variants, and snapshot it into `OrderItemAddOn` (already done for orders — extend the same treatment to the cart layer).

### 2.5 Stock model is denormalized and kept in sync by signals — fragile
`ProductVariant.stock` is a cached sum of `ProductVariantSize.stock`, maintained by `ProductVariantSize.save()/delete()` **and** a `post_save/post_delete` signal that both call `sync_stock_from_sizes()` — so every size save triggers the sync **twice**. `sync_stock_from_sizes` itself uses `.update()` (bypassing `ProductVariant.save`, price-history, and cache-invalidation signals).

- `apps/products/models.py` lines ~213–227, ~309–318, ~387–391

It works today, but this is a classic source of drift. **Recommendation:** pick one mechanism — either keep `stock` updated only in the checkout/service layer via `F()` expressions, or keep the signal but remove the `save()`-level sync (or vice versa). At minimum, deduplicate so sync runs once per write.

### 2.6 `DeliveryCharge` model/table is dead code — charges are hardcoded
`DeliveryChargeListAPIView` serves the table, but `CheckoutAPIView` ignores it entirely: it hardcodes `80.00 / 120.00` and infers location by string-matching `upazila == 'dhaka city'`. The `DeliveryCharge` table can be edited in admin and will have **zero effect** on what customers are charged.

- `apps/order/views.py` lines ~79–91
- `apps/order/models.py` `DeliveryCharge` (~241–250)

**Fix:** look up `DeliveryCharge` by the resolved `location` inside checkout (with a fallback), so admin edits actually work. Also note `ShippingAddress.delivery_charge` defaults to 80 regardless of zone.

### 2.7 No payment method / payment state on orders
This is COD-only, but `Order` has no `payment_method` or `payment_status` field. The moment online payment (bKash, SSLCommerz, etc.) is added you'll need a migration plus status semantics. Add `payment_method` (default `'cod'`) and `payment_status` (`'unpaid'/'paid'/'refunded'`) now while the schema is young.

### 2.8 Order status transitions are unvalidated
`DashboardOrderStatusUpdateAPIView` and admin actions accept **any** status string from `ORDER_STATUS` — `delivered → pending`, `cancelled → delivered`, skipping states, all allowed. Stock is only adjusted on transitions into/out of `cancelled` (`Order.save`, `apps/order/models.py` ~131–154), so an order can be "uncancelled" back to `delivered` and the stock math gets weird (it re-deducts stock on reinstate — that part is handled, but reinstating to `delivered` skips the whole fulfillment pipeline).

**Fix:** add a transition map (e.g., `pending → confirmed|cancelled`, `confirmed → processing|cancelled`, `processing → delivered|cancelled`, `delivered → (terminal)`, `cancelled → pending` only via explicit admin action) and enforce it in a service method used by both the API and admin.

### 2.9 `Order.clean()` minimum-order check never runs on the normal path
`Order.clean()` validates `MIN_ORDER_VALUE`, but `full_clean()` is never called — checkout manually re-checks `grand_total < MIN_ORDER_VALUE` (good), but admin-created orders bypass it entirely. Move the check into `save()` or a service layer so all creation paths enforce it.

---

## 3. Performance / N+1 issues

| Location | Problem |
|---|---|
| `ProductVariant.has_sizes` (`products/models.py` ~196) | Runs `sizes.filter(...).exists()` per variant — N+1 in cart loops, checkout loops, serializers. Cache the result or annotate. |
| Checkout stock checks (`order/views.py` ~114–136) | `variant.sizes.filter(...)` per cart item; sizes are not prefetched/locked up front. |
| `ProductVariant.price` property | Hits `product.discount` (reverse O2O) per access; checkout does `select_related('product')` but not `discount` → extra query per variant inside the transaction. |
| `ProfileAPIView.retrieve` (`user_auth/views.py` ~114–136) | Loads **all** orders into memory and sums `total_spent` in Python — use `aggregate(Sum(...))` with a status filter. |
| `Cart.get_active_cart` → `merge_guest_cart` (`cart/models.py` ~121–138) | For every authenticated cart request it queries for a guest cart by session key (1–2 extra queries), and `CartItemDetailAPIView.get_queryset` triggers the same merge on item reads/updates — a write-ish side effect on GET. |
| `CartItem.unit_price` / `total_price` | `self.addons.all()` per item → ensure `cart_item_addons__addon` is prefetched everywhere items are serialized (mostly done, but easy to regress). |

---

## 4. Architecture / code-organization smells

1. **`apps/dashboard` is becoming a god-app**: orders, products, groups/permissions, analytics, and soft-delete admin all live there. Staff-facing order endpoints (`dashboard/order_views.py`) arguably belong in `apps/order` behind a staff permission class — keeps the order bounded context self-contained. Same for product management → `apps/products`.
2. **Review logic is split across two apps**: customer order-reviews live in `apps/user_auth/views.py` (`WriteOrderReviewAPIView`) while the review domain lives in `apps/review`. Move it to `apps/review`.
3. **`apps/order/utils.py` mixes two unrelated concerns** (email + Discord webhook) in one file with a stray comment divider; split into `notifications/email.py` and `notifications/discord.py` (or a `services/` package).
4. **Checkout re-implements cart resolution** instead of reusing `Cart.get_active_cart()` — the two paths can drift (they already differ: checkout doesn't merge guest carts).
5. **Inline analytics imports** (`from apps.analytics.tracking import ...` inside view methods) — works, but hides the dependency; move to module level or inject via a service.
6. **`USE_TZ = False`** — `timezone.now()` returns naive datetimes everywhere. Consistent today, but it makes the codebase fragile if anything (a lib, a future migration) assumes aware datetimes. Recommend `USE_TZ = True` + `TIME_ZONE = 'Asia/Dhaka'`.
7. **SQLite/Postgres duality** — `IS_POSTGRES` guards exist for `ArrayField`/`GinIndex`, but `django.contrib.postgres` is unconditionally in `INSTALLED_APPS` and migrations may contain Postgres-only fields. Fine for dev, but ensure CI/tests run against Postgres since prod clearly does (`CONN_MAX_AGE`, psycopg2, Redis everywhere).
8. **`django-ratelimit` is in requirements but unused** — no throttling on login/register/checkout endpoints. Add DRF `throttle_classes` or `django_ratelimit` decorators to auth + checkout.
9. **Celery beat schedule is minimal** — only analytics sync. If you add cart cleanup, payment reconciliation, or order-auto-cancel tasks, they need entries there.
10. **`BaseModel.delete()` is soft-delete everywhere** — including `Cart` cleanup querysets and `FavoriteProduct.hard_delete()` calls in views. Audit every `.delete()` call site: some places probably intend hard deletes (guest cart merge, cart cleanup) and some soft (products, orders). The current mix is implicit and easy to get wrong.

---

## 5. Smaller correctness notes

- `generate_order_id()` produces 12 hex chars but `order_id` has **no `unique=True`** — add it.
- `Order.items_count` counts line items, not units — rename or compute `Sum('quantity')` if the frontend expects units.
- `OrderDetailAPIView` falls back to `uuid` lookup — fine, but see 1.1: for guests, prefer uuid-only access.
- `WriteOrderReviewAPIView` looks up orders by numeric `id` (`get_object_or_404(Order, id=order_id)`) while the rest of the API uses the public `order_id` string — inconsistent identifier semantics; standardize on `order_id`.
- `CheckoutInputSerializer` hardcodes BD phone regex — good — but `ShippingAddress.phone` is a plain `CharField(max_length=15)` in the model; validate consistently.
- `Cart.get_active_cart()` creates a cart row on every first visit (including bots/crawlers) — consider lazy creation only on first mutation.
- `ProductVariantSize.save()` calls `sync_stock_from_sizes()` and the signal calls it again (see 2.5) — dedupe.
- Templates: two different confirmation templates are referenced (`order/order_confirmation_email.html` vs `order/email/order_confirmation.html`) — verify both exist under `BASE_DIR.parent / 'templates'`; consolidate to one.

---

## 6. What's already good (keep doing this)

- `transaction.atomic()` + `select_for_update` around checkout stock validation/deduction — right instinct (needs the size-row locking fix above).
- Price snapshotting on `CartItem.unit_price_at_addition` / `OrderItem.product_price` / `OrderItemAddOn.addon_price` — correct approach for historical order integrity.
- `OrderStatusHistory` audit trail via `save()` — good pattern; just needs transition validation and the email signal removed.
- Redis-buffered analytics (`tracking.py`) with daily Celery sync — clean, zero-DB-write tracking design.
- Soft-delete `BaseModel` with `all_objects`/`alive()`/`dead()` managers — thoughtful, just needs consistent call-site discipline.
- Guest cart → user cart merge on login/register — good UX, needs the add-on/cap fixes.
- Nested admin inlines for order → items → add-ons — nice ops ergonomics.

---

## Priority roadmap

1. **Now (security/correctness):** fix public order lookup (1.1), `session_key` leak (1.4), cart row lock + idempotent checkout (1.2), real stock enforcement (1.3), dedupe confirmation emails (1.5).
2. **Next (business logic):** cart-line uniqueness constraint (2.2), merge add-ons + quantity cap (2.1), wire `DeliveryCharge` table into checkout (2.6), add `payment_method`/`payment_status` (2.7), enforce status transitions (2.8).
3. **Then (hygiene/perf):** schedule + hard-delete cart cleanup (2.3), add-on price snapshots (2.4), dedupe stock sync (2.5), fix N+1s (section 3), split dashboard/review responsibilities (section 4).
