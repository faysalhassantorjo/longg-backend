# Frontend Implementation Guide — Longg Fashion Backend

This document is the contract between the Django/DRF backend and any frontend
application (storefront, customer account area, and/or staff dashboard).
It covers **every endpoint**, auth/session rules, request/response shapes,
pagination, file uploads, and the synchronization rules you must follow so the
frontend never diverges from backend state.

---

## 1. Recommended architecture

You effectively have **two products** sharing one API:

| App | Audience | API surface |
|---|---|---|
| **Storefront** | Guests + customers | `core`, `products`, `categories`, `cart`, `orders` (customer), `auth`, `reviews` |
| **Dashboard** | Staff only (`is_staff` + groups/permissions) | `dashboard/*`, `analytics/*`, admin-only category writes |

Recommended split:

- **Next.js (App Router)** is a good fit: SSR/SSG for SEO-critical product and
  category pages, client components for cart/checkout/account.
- Alternatively **React + Vite** if you don't need SSR — but product pages
  benefit from SSR for SEO.
- Keep the dashboard as a **separate route group or separate app** — it has a
  different authz model (staff permissions) and should not ship to customers.

```
frontend/
├── app/(storefront)/        # public shop
├── app/(account)/           # login, profile, orders, reviews
├── app/(dashboard)/         # staff panel — gate on is_staff
└── lib/api/                 # typed API client (see §4)
```

---

## 2. Base URL & environment

- API prefix: `/api/v1/` on the Django host.
- Dev: `http://localhost:8000` (run `python manage.py runserver`).
- Media files are served at `/media/...` — image fields return **relative
  URLs** like `/media/product_thumbnails/x.jpg`. Always resolve them against
  the API origin: `apiUrl('/media/...')`.
- Admin site exists at `/admin/` (Django admin) — do not build features on it;
  use the `/api/v1/dashboard/` endpoints instead.

### CORS — you must configure this

`CORS_ALLOWED_ORIGINS` currently only contains `http://localhost:3000`.
**Before deploying**, add your frontend origins in `config/settings.py`:

```python
CORS_ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "https://your-storefront-domain.com",
    "https://your-dashboard-domain.com",
]
```

`CORS_ALLOW_CREDENTIALS = True` is already set — cookies will work cross-origin.

---

## 3. Authentication & session rules (IMPORTANT)

The backend uses **Django session auth** (`SessionAuthentication`) plus
`BasicAuthentication`. There are **no JWTs** — auth state lives in cookies.

### Rules

1. **Always send credentials**: `fetch(url, { credentials: 'include' })` or
   axios `withCredentials: true`. Without this, login will appear to succeed
   but subsequent requests stay anonymous.
2. **CSRF is enforced** on every unsafe method (POST/PUT/PATCH/DELETE) for
   session-authenticated requests. DRF checks the `X-CSRFToken` header against
   the `csrftoken` cookie.
   - The `csrftoken` cookie is issued on the first response that renders/uses
     CSRF (any GET to the API works, e.g. `GET /api/v1/cart/`).
   - Read it (it's not `HttpOnly`) and send it as `X-CSRFToken` on mutations.
   - Axios: `xsrfCookieName: 'csrftoken'`, `xsrfHeaderName: 'X-CSRFToken'`
     handles this automatically with `withCredentials: true`.
3. **Session cookie** (`sessionid`) is `Secure` + `SameSite` in production —
   the frontend must be on the same site or a properly configured subdomain.
   If frontend and API are on different registrable domains, cookies won't be
   sent — host them under one domain (e.g. `api.example.com` + `www.example.com`
   won't share cookies unless `SESSION_COOKIE_DOMAIN` is set — coordinate with
   backend).
4. **Guest carts are session-based**. Adding to cart creates a server-side
   cart keyed by `sessionid`. Guests can browse, cart, and checkout **without**
   an account. On login/register the backend **automatically merges** the
   guest cart into the user's cart — you do not need to do anything special,
   just refetch the cart after login.
5. **Logout**: `POST /api/v1/auth/logout/` — send CSRF header.

### Who can call what

| Level | Meaning |
|---|---|
| `AllowAny` | No auth needed (storefront browsing, guest cart/checkout) |
| `IsAuthenticated` | Any logged-in customer |
| `IsAdminUser` | Django `is_staff`/`is_superuser` (category writes, review creation) |
| `IsStaffUser` | `is_authenticated && is_staff` (orders, products, soft-delete) |
| `HasAnyGroup('Moderators','Admins')` | Product list management |
| `HasDashboardPermission('<codename>')` | Fine-grained dashboard perms (`view_analytics`, `manage_groups`, …) |

The frontend should hide UI based on `user.is_staff` and, for the dashboard,
the groups/permissions returned by the profile/groups endpoints.

---

## 4. API client conventions

### Response envelopes are INCONSISTENT — handle per-endpoint

The API does not have one uniform envelope. Documented shapes:

| Style | Used by |
|---|---|
| `{"message": "...", "data": {...}}` | Cart endpoints |
| `{"status": "success"/"error", "message": "...", "data"/"order_id"/"errors": ...}` | Checkout |
| `{"detail": "..."}` or `{"<field>": ["error"]}` | DRF default errors, auth |
| Bare serialized object / DRF paginated `{count,next,previous,results}` | Most `ListAPIView`s |
| Custom dashboard payloads | `dashboard/*`, `analytics/*` |

**Recommendation:** write a thin client that returns `{ data, error }` and
normalize at the call site — don't force one envelope.

### Pagination

`DEFAULT_PAGINATION_CLASS = PageNumberPagination`, `PAGE_SIZE = 10`.
List endpoints return:

```json
{ "count": 123, "next": "...?page=2", "previous": null, "results": [...] }
```

Query params: `?page=N`. Some endpoints add extra keys into the same object
(e.g. dashboard product list adds `stats`).

### Errors

- `400` — validation; body is either `{"detail": "..."}` or field-keyed
  `{"field": ["msg"]}` or checkout's `{"status":"error","message","errors"}`.
- `401` — not authenticated (session expired). Redirect to login, then retry.
- `403` — authenticated but lacking permission/group.
- `404` — not found **or deliberately hidden** (e.g. someone else's order
  returns 404, not 403 — don't leak existence).
- `409` — checkout race/duplicate; safe to retry once.
- `429` — rate limited (login 10/min, register 5/hr, checkout 10/hr,
  cart mutations 60/min). Show a cooldown message.

---

## 5. Complete endpoint reference

### 5.1 Storefront core — `api/v1/` (AllowAny, cached ~20 min server-side)

| Method & path | Purpose | Response |
|---|---|---|
| `GET /` | Homepage payload | `{collections, categories, parent_categories, new_arrivals, featured_products, categories_with_products}` — see shapes below |
| `GET /search/?q=` | Product search (name/category/collection/tags) | paginated `CoreProductSerializer` |
| `GET /collections/<id>/products/` | Products in a collection | paginated `CoreProductSerializer` |
| `GET /categories/<id>/children/` | Child categories of a parent | paginated `CoreCategorySerializer` |
| `GET /categories/<id>/products/` | Products in a category | paginated `CoreProductSerializer` |

`CoreProductSerializer` (lightweight card):
`{id, name, slug, image, price, stock_status, total_stock}`
`stock_status`: `in_stock` | `low_stock` (<5) | `out_of_stock`.

`CoreCategorySerializer`: `{id, name, slug, image, is_parent, parent}`
`CoreCollectionSerializer`: `{id, name, slug, image, mobile_image, hero}`

> Home data is server-cached ~20 min and invalidated on product/category/
> collection/discount writes — after admin changes it may lag briefly.

### 5.2 Categories — `api/v1/categories/`

| Method & path | Auth | Purpose |
|---|---|---|
| `GET /` | Any | List categories `{id,name,slug,is_parent,parent,image,image_url,size_chart,created_at}` |
| `POST /` | **Admin** | Create category (multipart if image) |
| `GET /<id>/` | Any | Category detail |
| `PUT/PATCH/DELETE /<id>/` | **Admin** | Update/delete |
| `GET /collections/` | Any | List collections `{id,name,slug,hero,image,image_url,mobile_image,mobile_image_url,start_date,end_date}` |
| `POST /collections/` | **Admin** | Create collection |
| `GET/PUT/PATCH/DELETE /collections/<id>/` | Any (writes: Admin) | Collection detail |

Categories are self-referential (`parent` → `children`). `is_parent=True`
marks top-level groups; `parent_categories` + `categories` in the home payload
map the tree.

### 5.3 Products — `api/v1/products/`

| Method & path | Purpose |
|---|---|
| `GET /?q=&category=&collection=&featured=true` | Paginated product list (`ProductBasicSerializer`) |
| `GET /<slug>/` | Full product detail — returns `{"product": {...}, "is_favorited": bool}` |
| `GET /addons/` | Active add-ons `{id,name,price,is_active,image,imageURL,...}` (all fields) |

**`ProductBasicSerializer`** (list cards):
`{id, name, slug, variants[], display_image, display_price, stock_status, total_stock}`

**`ProductSerializer`** (detail):
```
{id, name, slug, description (HTML), tags[], is_active, in_stock,
 is_featured, is_new, get_size_chart, category, collection,
 variants[], discount, addons[], related_products[],
 display_image, stock_status, total_stock, created_at}
```

**`variants[]`** (`ProductVariantSerializer`):
```
{id, variant_type, base_price, price, stock, stock_status,
 has_sizes, sizes[], images[], get_variant_type_display}
```
- `price` = discounted price (Discount is product-level, date-ranged, percent).
- `sizes[]` = `{id, size, stock, stock_status}` — present when `has_sizes`.
- `images[]` = `{id, variant, image, image_url, is_primary}`.
- `variant_type` is a free string ("single", "polo", …) — `unique_together`
  per `(product, variant_type)`.

**`discount`**: `{id, name, percent, start, end, is_active}` or `null`.
**`addons[]`**: `{id, name, price, is_active, image, imageURL, ...}`.
**`related_products[]`**: up to 4 `ProductBasicSerializer` matched by tags.

> Product detail is Redis/LocMem cached ~20 min; `is_favorited` is computed
> per-request for logged-in users.

### 5.4 Cart — `api/v1/cart/` (guest OK; merges on login)

All responses use `{"message","data"}` / `{"message","cart_count","data"}`.

| Method & path | Body | Notes |
|---|---|---|
| `GET /` | — | Full cart: `{id,user,status,expires_at,total_price,total_items_count,distinct_items_count,items[],created_at}` |
| `POST /create/` | — | Ensure cart exists, returns it |
| `POST /add-item/` | see below | 201 on success |
| `GET/PATCH/DELETE /items/<id>/` | `{quantity}` for PATCH | Update qty (1–10) or remove |
| `DELETE /clear/` | — | Remove all items |

**Add-to-cart body** (JSON):
```json
{
  "product_variant": 12,          // or "variant_id"
  "quantity": 2,                  // 1–10
  "selected_size": "M",           // REQUIRED iff variant.has_sizes
  "customization_note": "...",    // optional, part of line identity
  "addons": [3, {"addon_id": 4, "addon_size": "L"}]
}
```

**Cart item shape**:
```
{id, product_variant, product_name, selected_size, quantity,
 customization_note, unit_price, total_price, cart_item_addons[]}
```
`cart_item_addons[]` = `{id, addon, addon_name, addon_price, addon_size, price_at_addition}`.
`unit_price` = variant.price + Σ addon prices; `total_price` = × quantity.

**Business rules the UI must respect:**
- Max **10 units per line**, max **50 unique lines** per cart.
- Same variant+size+note = same line (quantity increments). Different note or
  size = separate line.
- Stock is validated at add-time AND re-validated at checkout — always handle
  the checkout "insufficient stock / price changed" errors by refreshing cart.
- Prices shown are live; `unit_price_at_addition` drift causes checkout to
  reject with "Price changed … refresh your cart" — refetch cart and re-show.
- Cart expires 7 days after creation (sliding only on creation, not activity).

### 5.5 Checkout & orders — `api/v1/orders/`

| Method & path | Auth | Purpose |
|---|---|---|
| `GET /checkout-summary/` | Any | `{cart: CartSerializer, delivery_charges: [{id,location,location_display,charge}]}` |
| `POST /checkout/` | Any (guest OK) | Create order from cart — see below |
| `GET /delivery-charges/` | Any | Delivery zones & charges |
| `GET /` | **Auth** | My orders (paginated `OrderSerializer`, newest first) |
| `GET /<order_id>/` | Owner/session only | Order detail (404 for others) |

**Checkout body** (JSON):
```json
{
  "name": "Full Name",            // ≥2 chars
  "phone": "01712345678",         // BD format 01[3-9]XXXXXXXX, exactly 11 digits
  "email": "optional@email.com",
  "division": "Dhaka", "district": "Dhaka", "upazila": "Dhaka City",
  "area": "Road no, block...",    // ≥5 chars — the actual address
  "instructions": "Leave at gate",
  "delivery_zone": "inside_dhaka",   // or "outside_dhaka"; optional
  "payment_method": "cod"            // cod | bkash | sslcommerz | card (default cod)
}
```

**Delivery charge resolution**: `delivery_zone` wins; otherwise the backend
guesses `inside_dhaka` when `upazila`/`district` equals "dhaka city"
(case-insensitive). Charge comes from the `DeliveryCharge` table
(`inside_dhaka`/`outside_dhaka` rows — currently 80/120 ৳ fallback).

**Success**: `201 {"status":"success","message","order_id","data": OrderSerializer}`.

**Failure modes to handle in UI:**
- `400 {"status":"error","message"}` — empty cart, validation, stock, price
  drift, min order value (grand total incl. delivery must be ≥ **100 ৳**).
- `409` — concurrent checkout; safe to retry.
- `429` — checkout throttled (10/hour).

**`OrderSerializer`**:
```
{id (pk), uuid, order_id (public, e.g. "C06898FA9CE5"), user, status,
 total_amount, total_payable_amount, order_total, total_payable,
 items_count, notes, order_notes, source, coupon_code,
 payment_method, payment_status,
 shipping_address{...}, items[], status_history[], created_at, updated_at}
```

- `status`: `pending → confirmed → processing → delivered`, or `cancelled`
  (transitions are enforced — invalid jumps are rejected).
- `payment_status`: `unpaid | paid | refunded | failed`.
- `items[]`: `{id, product_variant, product_name, product_price,
  product_size, customization_note, quantity, item_total_price, addons[]}`
  where `addons[]` = `{id, addon, addon_name, addon_price, addon_size}` —
  **prices are snapshots**, immune to later catalog changes.
- `status_history[]`: `{id, from_status, to_status, changed_by_username,
  changed_at, notes}` — render as a timeline.
- `items_count` = number of **line items**, not units.

> After a successful checkout the cart becomes `used` — refetch cart (it will
> be empty/new) and route to an order-confirmation page using `order_id`.
> Guests can view the order via `GET /orders/<order_id>/` **only while the
> same session cookie is present** — persist it (don't clear cookies).

### 5.6 Auth & account — `api/v1/auth/`

| Method & path | Body | Response |
|---|---|---|
| `POST /login/` | `{username, password}` | `{message, user, profile}` — sets session cookie |
| `POST /register/` | `{username, email?, password1, password2}` (password ≥8) | `{message, user, profile}` — auto-login |
| `POST /logout/` | — | `{message}` |
| `GET /profile/` | — (Auth) | `{profile, stats, favorites}` — see below |
| `PUT/PATCH /profile/` | `{first_name?, last_name?, email?, phone?, address?, city?}` | `{message, profile}` |
| `GET /favorites/` | — (Auth) | paginated favorites `{id, product, product_name, product_slug, product_thumbnail, created_at}` |
| `POST /favorites/toggle/<product_id>/` | — (Auth) | `{status, is_favorited, message, favorites_count}` |
| `GET /reviews/write/<order_id>/` | — (Auth) | Reviewable items for a **delivered** order: `{order_id, items:[{order_item_id, product_id, product_name, reviewed, review_id, review_text}]}` |
| `POST /reviews/write/<order_id>/` | multipart: `order_item_id`, `review`, `media_files[]` (≤ max) | `{message, review_id}` |

**`GET /profile/` stats**: `{orders_count, favorites_count, reviews_count,
total_spent, reviewed_order_ids[]}` — use `reviewed_order_ids` to show
"Reviewed" badges. `total_spent` excludes cancelled orders.

> Note: the review URL uses the order's **numeric `id`** (not `order_id`
> string) — the profile/orders list gives you `id`.

### 5.7 Reviews — `api/v1/reviews/`

| Method & path | Auth | Purpose |
|---|---|---|
| `GET /` | Any | Paginated review feed |
| `GET /<id>/` | Any | Review detail + `related_reviews`, `prev_review_id`, `next_review_id` |
| `GET /products/<slug>/` | Any | Reviews for a product |
| `POST /create/` | **Admin** | Create review post (multipart: `media_files[]` **or** `youtube_video_url` + `media_source`) |
| `POST /like/` | Any (session fingerprint for guests) | `{review_id}` → `{liked, likes_count}` |
| `GET /product-search/?q=` | Admin | Product picker search (max 30) |

**Review shape**: `{id, user{id,user_type,username}, product{name,slug,image,price},
review, media{media_list[],media_count}, user_type, post_type, order_id,
likes_count, created_at, liked, media_source, youtube_video_url}`

- `media.media_list[]` items: `{media_type: 'image'|'video', file}` or for
  YouTube `{media_type:'youtube', file, youtube_video_id}` — resolve `file`
  against `/media/`; embed YouTube via `youtube_video_id`.
- `liked` is per-session (works for guests via fingerprint).
- `post_type`: `review` | `product_arrival`. `user_type`: `customer` |
  `influencer` | `admin`.

### 5.8 Dashboard (staff) — `api/v1/dashboard/`

All require staff. `IsStaffUser` unless noted.

| Method & path | Permission | Purpose |
|---|---|---|
| `GET /` | `view_analytics` | Overview KPIs + `recent_orders` + `graph` (7-day) + top products |
| `GET /analytics-legacy/?date_range=&start_date=&end_date=` | `view_analytics` | Legacy analytics |
| `GET /products/?q=&category=&status=&sort=` | Moderators/Admins group | Product list + `stats` in response |
| `POST /products/upload/` | Staff | **Create product — multipart, see §6** |
| `PATCH /products/<slug>/edit/` | Staff | Update product |
| `DELETE /products/<id>/delete/` | Staff | Soft-delete product |
| `POST /products/bulk-action/` | Staff | `{product_ids[], action: in_stock\|out_stock\|activate\|deactivate\|bulk_delete}` |
| `GET /orders/?q=&status=` | Staff | Orders sorted by status priority |
| `GET /orders/<order_id>/` | Staff | Order detail (accepts `order_id` or numeric id) |
| `POST /orders/<order_id>/update-status/` | Staff | `{status}` — **validated transitions**, 400 on invalid |
| `GET /soft-deleted/?q=<model_type>&page=` | `manage_groups` | Restore bin (`order\|product\|cart`) |
| `POST /soft-deleted/bulk-action/` | Staff | `{model_type, selected_ids[], action: restore\|hard_delete}` |
| `GET/POST /groups/` | `manage_groups` | Groups `{id,name,permissions[],permission_ids[],user_count}` |
| `GET/PUT/PATCH/DELETE /groups/<id>/` | `manage_groups` | Group detail (critical groups protected) |
| `GET/POST /permissions/` | `manage_groups` | Permissions `{id,name,codename,content_type}` |
| `DELETE /permissions/<id>/` | `manage_groups` | Delete permission |
| `GET /user-groups/?q=&group=` | `manage_groups` | Users + groups |
| `POST /user-groups/<user_id>/assign/` | `manage_groups` | `{groups: [ids]}` — replaces assignments |
| `POST /user-groups/<user_id>/remove/<group_id>/` | `manage_groups` | Remove one group |

### 5.9 Analytics — `api/v1/analytics/`

All require `view_analytics` permission. Date filter params (query string):

- `date_range` (or alias `range`): one of `today`, `yesterday`, `last_7_days`,
  `last_30_days`, `this_month`, `last_month`, `this_year`, `all_time`,
  `custom` — aliases `all`, `this_week`, `prev_week`, `prev_month` also work.
- `start_date` + `end_date` (`YYYY-MM-DD`) — required when `date_range=custom`.

Every response includes `meta.range_choices` so you can render the picker
dynamically.

| Path | Returns |
|---|---|
| `GET /` | `{meta, overview, order_analytics}` |
| `GET /orders/` | `{meta, data, delivery_data}` |
| `GET /products/` | `{meta, data}` |
| `GET /carts/` | `{meta, data}` |
| `GET /customers/` | `{meta, data}` |
| `GET /inventory/` | `{meta, data, discount_data}` |

`meta` always contains `{current_range, start_date, end_date,
date_range_display, range_choices}` — drive your date-picker from
`range_choices` (values above).

---

## 6. File uploads (multipart/form-data)

Several endpoints require `multipart/form-data`, **not JSON**:

- `POST /api/v1/dashboard/products/upload/` — product creation uses an
  **indexed field convention** (repeat per variant `i = 0,1,2…`):
  - Scalars: `name`, `description`, `is_active`, `in_stock`, `is_featured`,
    `is_new`, `category`, `collection`, `tags` (comma string or list),
    `thumbnail` (file), `size_chart` (file), `addons` (list of ids),
    `enable_discount`, `discount_percent`, `discount_start`, `discount_end`,
    `discount_name`.
  - Per variant `i`: `variant_type_i`, `base_price_i`, `stock_i`,
    `has_sizes_i`, `size_name_i[]`, `size_stock_i[]` (parallel lists),
    `images_i[]` (files), `primary_image_i` (index).
- `PATCH /api/v1/dashboard/products/<slug>/edit/` — same conventions, partial.
- `POST /api/v1/auth/reviews/write/<order_id>/` — `order_item_id`, `review`,
  `media_files[]`.
- `POST /api/v1/reviews/create/` — `product`, `user_type`, `review`,
  `post_type`, `media_source` (`upload`|`youtube`), `youtube_video_url` **or**
  `media_files[]` (mutually exclusive).
- Category/collection create — `image` file fields.

Images: JPG/PNG/WEBP, ≤5 MB (product); review media validated by
`apps/core/validators.py`.

---

## 7. Synchronization rules — keep frontend & backend consistent

The backend is the **single source of truth**. Follow these rules:

### Cart
- **Never keep a local copy of prices/stock as truth.** The cart lives on the
  server (session for guests, user for accounts). Always render from
  `GET /cart/`.
- After login/register, **refetch the cart** — the guest cart was merged
  server-side (same variant+size+note lines combine, quantity caps at 10).
- After checkout, the cart is `used` — refetch; it'll be empty or a fresh cart.
- You may cache cart data briefly (React Query `staleTime` ~30s) but invalidate
  on every mutation.

### Products & catalog
- Storefront product/category/collection/home responses are cached server-side
  (~20 min) and invalidated on writes — expect eventual consistency, not
  instant. Don't fight it; it's by design.
- Prices can change via `Discount` windows — always use `price`/`display_price`
  from the API, never compute discounts client-side.
- `stock_status`/`has_sizes`/`sizes` drive UI (disable size options with
  `stock_status='out_of_stock'`).

### Orders
- Order status transitions are enforced server-side; the dashboard status
  endpoint returns 400 on illegal jumps — surface the error, don't retry.
- After any staff status change, refetch order lists (or invalidate queries).
- Guests must preserve the session cookie to view their order — warn against
  "clear cookies" flows on the confirmation page.

### Auth & permissions
- `is_staff` on `user` + group membership decide dashboard access. Fetch
  `/auth/profile/` after login; for fine-grained dashboard perms use the
  groups endpoints (`/dashboard/user-groups/`, `/dashboard/groups/`).
- Session expiry → 401 → redirect to login and retry the original request.

### Reviews
- `liked` state is per-session; refetch review lists after liking.
- Customers can only review **delivered** orders, once per order item —
  `/auth/profile/` `reviewed_order_ids` tells you which are done.

### Suggested data layer
- **TanStack Query** (React Query) or SWR: server state cache + invalidation.
  Keys like `['cart']`, `['product', slug]`, `['orders']`, `['home']`.
- A single `apiClient` wrapping fetch/axios with `credentials:'include'`,
  CSRF header injection, JSON vs FormData handling, and 401→login redirect.
- TypeScript types generated from this document (or hand-written per §5).

---

## 8. Gotchas checklist

- [ ] `credentials: 'include'` on **every** request.
- [ ] `X-CSRFToken` header on all mutations (axios `xsrfCookieName` handles it).
- [ ] Add your frontend origin(s) to `CORS_ALLOWED_ORIGINS` before deploy.
- [ ] Same-site cookie strategy for api + frontend domains.
- [ ] Image/media URLs are relative → prefix with API origin.
- [ ] Guest checkout works without login — don't force registration.
- [ ] Min order total **100 ৳ including delivery** — validate client-side
      using `checkout-summary` but still handle the server error.
- [ ] Phone must match `^01[3-9]\d{8}$` — validate before submit.
- [ ] Rate limits: login 10/min, checkout 10/hr — debounce + show 429s.
- [ ] Product create/edit is **multipart with indexed field names** — the
      trickiest contract in the API; build a dedicated form serializer.
- [ ] `order_id` (public string) vs `id` (numeric pk) vs `uuid` — three
      different identifiers; order detail accepts `order_id` or `uuid`,
      review endpoints use numeric `id`, dashboard accepts either.
- [ ] Response envelopes differ per endpoint — normalize in the client.
- [ ] `items_count` on orders = line items, not units.
- [ ] `GET /orders/<id>/` returns **404** (not 403) for non-owners — treat as
      "not found", don't leak.

---

## 9. Quick-start request examples

```bash
# Home
curl -c cookies.txt http://localhost:8000/api/v1/

# Login (CSRF cookie already set by the GET above)
TOKEN=$(grep csrftoken cookies.txt | awk '{print $NF}')
curl -b cookies.txt -c cookies.txt -X POST http://localhost:8000/api/v1/auth/login/ \
  -H "X-CSRFToken: $TOKEN" -H "Content-Type: application/json" \
  -d '{"username":"user","password":"pass"}'

# Add to cart (guest or auth — same endpoint)
curl -b cookies.txt -c cookies.txt -X POST http://localhost:8000/api/v1/cart/add-item/ \
  -H "X-CSRFToken: $TOKEN" -H "Content-Type: application/json" \
  -d '{"product_variant":1,"quantity":2,"selected_size":"M","addons":[3]}'

# Checkout
curl -b cookies.txt -X POST http://localhost:8000/api/v1/orders/checkout/ \
  -H "X-CSRFToken: $TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"Test User","phone":"01712345678","area":"House 1, Road 2","delivery_zone":"inside_dhaka"}'
```
