# Architecture decisions

Every entry is a trade-off that a reviewer could reasonably have decided the
other way. The point of this file is that each one has a stated reason, so the
next person can disagree on purpose rather than by accident.

---

## 1. `Profile` with a `OneToOneField` instead of a custom user model

**Decision.** Keep `django.contrib.auth.User` and attach a `Profile`.

**Why.** Swapping `AUTH_USER_MODEL` is only cheap before the first migration.
After that it requires dropping and rebuilding every table with a foreign key to
`auth_user` — order history included.

**Cost.** One extra join wherever a role is needed, paid with
`select_related("profile")` in the selectors. `get_role()` is the only place that
reads it, so the cost is bounded and measurable.

**If starting over:** a custom user model from commit one, every time. This is a
migration-history constraint, not a preference.

---

## 2. Initial migrations were regenerated rather than altered

**Decision.** The three apps' `0001_initial` migrations were rewritten from
scratch for the new schema.

**Why.** The schema changes were extensive (snapshots, UUIDs, constraints, new
models). A stack of twenty incremental migrations against a database that has
never held production data is archaeology nobody will read.

**Cost — and it is a real one.** This is **destructive to any existing
database**: `migrate` on a populated database will fail. For a pre-production
project that is the right call. If this repo already has real data anywhere, the
correct path is to restore the original `0001_initial` files from git history
and write incremental migrations instead.

---

## 3. Services and selectors, not fat serializers

**Decision.** Business logic lives in `services.py`; reads in `selectors.py`.
Views do no ORM work and open no transactions.

**Why.** The original code ran a 40-line stock-mutating transaction inside
`OrderCreateSerializer.create()`. Serializers are the wrong home for that: they
are instantiated by DRF, coupled to request context, and give no natural place
for a transaction boundary or a row lock. A Celery task that needed the same
rules would have to fake a request to reuse them.

**Cost.** More files per app, and a service call is one more indirection to read.

---

## 4. Row locks everywhere, in primary-key order

**Decision.** `select_for_update()` before every check-then-write, always
ordered by primary key.

**Why.** `transaction.atomic` alone does not prevent lost updates under READ
COMMITTED. It is the lock, not the transaction, that serialises concurrent
cancels. And an unordered `SELECT ... FOR UPDATE ... WHERE id IN (...)` acquires
locks in planner order, so two carts with the same two dishes in opposite order
deadlock — one global lock order makes that impossible.

**Cost.** Checkouts touching the same dish serialise. That is the intended
behaviour: inventory is a shared resource.

**Related detail.** `select_for_update(of=("self",))` where `select_related`
pulls in a nullable relation — Postgres rejects `FOR UPDATE` on the nullable side
of an outer join, and locking the joined row would be wrong anyway.

---

## 5. Idempotency in Postgres, not Redis

**Decision.** `IdempotencyRecord` is a table; the unique constraint is the lock.

**Why.** An idempotency guarantee that disappears on a cache flush is not a
guarantee. The unique index also *is* the concurrency primitive — two parallel
retries race to INSERT and exactly one wins — so no separate lock is needed.

**Cost.** One write before and one after each guarded request.

**Sub-decisions.**
- Only 2xx responses are stored; a failure releases the key so a retry can retry.
- A key reused with a different body is an error, not a replay — silently
  replaying would hide a client bug and drop a real order.
- An `IN_PROGRESS` record older than two minutes can be taken over, so one
  crashed worker does not poison that key until its TTL.

---

## 6. Throttles fail **open** when the cache is down

**Decision.** `ResilientThrottleMixin` allows the request and logs at ERROR.

**Why.** django-redis with `IGNORE_EXCEPTIONS=True` returns `None` instead of
the supplied default, and DRF then calls `len(None)` — a Redis blip would 500
*every throttled endpoint*, which is the whole API. Failing closed converts a
cache outage into a total outage.

**Cost.** Rate limiting is absent during a cache outage. Accepted because
throttling is a mitigation, not the security boundary: authentication and
permissions are unaffected, nginx still rate limits at the edge, and the ERROR
log makes the degraded state visible.

**Reasonable disagreement:** fail closed on `auth` specifically, trading login
availability for brute-force protection.

---

## 7. Error responses are wrapped, success responses are not

**Decision.** Errors use `{"success": false, "error": {...}}`. Success responses
are plain DRF payloads.

**Why.** The asymmetry is deliberate. A uniform error envelope has real value —
one error path in the client instead of three. Wrapping success payloads in
`{"success": true, "data": ...}` would break DRF's pagination contract, add a
layer to every generated OpenAPI schema, and force every client model to unwrap.

**Cost.** A client cannot branch on the presence of one key alone; it branches on
the HTTP status, which is what status codes are for.

---

## 8. 409 for state conflicts, 400 for validation

**Decision.** An invalid status transition is `409`, not `400`.

**Why.** They demand different client behaviour. `400` means *fix the form*;
`409` means *your view of the server is stale — refetch and re-render*. The
original code returned 400 for both, so a client could not tell them apart.

---

## 9. Public UUIDs, internal integer primary keys

**Decision.** `public_id` (UUID) on `Order` and `Payment`, used in URLs; the
`BigAutoField` primary key stays internal.

**Why.** Sequential ids in URLs leak business volume (`/orders/4213/`) and invite
enumeration. UUID primary keys, on the other hand, make every foreign key and
index wider and fragment B-tree inserts. Keeping both gets the privacy without
the write amplification.

**Cost.** One extra unique index per table, and two identifiers to keep straight.

---

## 10. Full line snapshots, soft-deleted dishes

**Decision.** `OrderItem` copies name, description and price; `menu_item` is
`SET_NULL`; dishes are archived, never deleted.

**Why.** The original code snapshotted the price but read the *name* live
through the foreign key — renaming a dish silently rewrote every historical
receipt. And `on_delete=PROTECT` meant a dish could never be removed once
ordered, so the catalogue could only ever grow.

**Cost.** Duplicated strings per line, and two sources for a dish's name. The
constraint `subtotal = unit_price * quantity` keeps the copies self-consistent.

---

## 11. `reserved_quantity` instead of inferring restock from `quantity`

**Decision.** Each line records how much stock it actually reserved; cancelling
returns exactly that and zeroes it.

**Why.** Restocking `quantity` is wrong twice over: a double cancel credits
inventory twice, and an order created without a reservation (admin, import)
invents inventory from nothing. Making the reservation explicit makes the
release idempotent by construction.

---

## 12. Database constraints as well as validators

**Decision.** `CheckConstraint` for every money and quantity invariant, even
where a serializer already validates it.

**Why.** Validators only run through forms and serializers. They do not cover the
shell, the admin, data migrations, or `.update()`. `MinValueValidator(0)` on
`price` did not stop `MenuItem.objects.filter(...).update(price=-5)`.

**Cost.** A constraint violation surfaces as a 500 rather than a field error, so
the application layer must still validate first. That is the intended order:
validators for good UX, constraints so corruption is impossible.

---

## 13. Static Celery beat schedule, not `django-celery-beat`

**Decision.** `CELERY_BEAT_SCHEDULE` in settings.

**Why.** The schedule is version controlled, reviewable in a pull request, and
identical across environments. A database-backed schedule is runtime-editable,
which is also how it silently drifts from the code.

**Cost.** Changing a schedule needs a deploy. Correct for three infrastructure
jobs; revisit if operators ever need to retune cadences live.

---

## 14. Cache invalidation by version bump

**Decision.** Menu cache keys embed a version counter; invalidation increments it.

**Why.** `delete_pattern("menu:*")` is O(keyspace) and not atomic. Incrementing
an integer is O(1) and orphans every old key at once. Invalidation runs in
`transaction.on_commit`, so a concurrent reader cannot repopulate the cache from
the old committed state microseconds before the new one lands.

**Cost.** Old entries linger until their TTL expires — harmless, since nothing
can reach them.

---

## 15. Staff reads bypass the cache

**Decision.** `is_admin(request.user)` skips the cached list path.

**Why.** Staff must see their own writes immediately; a stale menu is confusing
for a customer and unworkable for the person editing it. There are a handful of
staff and potentially thousands of customers, so the cache still covers nearly
all traffic.

---

## 16. Promo validation is deliberately uninformative

**Decision.** Unknown, disabled and mistyped codes return the same code and the
same message; the endpoint is authenticated and rate limited at 15/hour.

**Why.** Distinguishing "no such code" from "that code is disabled" turns the
endpoint into an oracle for enumerating valid codes.

**Cost.** A customer with a genuinely disabled code gets a vaguer message.
Support can see the difference in the logs.

---

## 17. Payments are many-per-order with a partial unique index

**Decision.** `Payment` is a `ForeignKey`, with
`UniqueConstraint(fields=["order"], condition=Q(status="succeeded"))`.

**Why.** A declined card followed by a successful one is normal and both attempts
must be auditable, so one-to-one is wrong. But *at most one settled payment per
order* is the invariant that actually matters, and a partial index enforces it
even under concurrency.

**Known gap.** The provider call is stubbed and currently runs inside the row
lock. A real integration must not hold a database lock across a network call: the
shape is create `PENDING`, commit, call the provider, settle from its webhook.
The lock, the uniqueness guarantee and the idempotency wrapper are already in
place for that.

---

## 18. The JWT `role` claim is for rendering only

**Decision.** Tokens carry `username` and `role`; authorisation re-reads the role
from the database on every request.

**Why.** A claim is a snapshot. A user demoted thirty seconds ago still holds a
token asserting the old role for up to fifteen minutes. The claim saves the
frontend a round trip when choosing which screen to render; it must never decide
what the server permits. A test mints a token with a forged `admin` role and
asserts it is refused.

**Cost.** Every authorised request reads the profile — one indexed join.

---

## 19. Invisible resources return 404, not 403

**Decision.** Visibility is enforced by scoping the queryset per actor, so an
order the caller may not see simply is not found.

**Why.** `403` confirms the resource exists. Scoping in the selector also means
the rule cannot be forgotten in a new view — list endpoints never call
`has_object_permission` at all, so an object-level check alone would leave the
list endpoint wide open.

---

## 20. Email uniqueness via raw SQL

**Decision.** A partial functional unique index on `LOWER(email)`, created with
`RunSQL` and `CREATE INDEX CONCURRENTLY`.

**Why.** `auth.User.email` is not unique, and the serializer check is a
check-then-act race — two concurrent registrations both pass it. A model
constraint is not an option because the model belongs to `django.contrib.auth`.
`WHERE email <> ''` keeps existing blank-email superusers legal; `CONCURRENTLY`
(with `atomic = False`) avoids locking the table on deploy.

---

## 21. Query-count tests assert exact numbers

**Decision.** `django_assert_num_queries(3)`, not "fewer than 20".

**Why.** A loose bound tolerates exactly the regression the test exists to catch.
When a count legitimately changes, the diff forces a reviewer to look at why.
Where the real property is "constant regardless of input", the test asserts that
directly — checkout is compared at 1 line versus 10 lines rather than against a
magic number.

**Cost.** Unrelated changes occasionally need the number updated. That is the
feature.

---

## 22. Concurrency tests use real threads

**Decision.** `transactional_db` plus a `threading.Barrier`, marked
`concurrency`.

**Why.** A lost update or a double restock only exists *between* transactions. A
single-connection test can never observe one, so a test suite without these
proves nothing about the locking.

**Cost.** They are slower and truncate tables, so they run last. `-m "not
concurrency"` skips them during tight local iteration; CI always runs them.

---

## 23. Post-commit side effects never fail the request

**Decision.** Celery dispatch from `transaction.on_commit` goes through
`core.enqueue.safe_delay`, which logs at ERROR and swallows the exception.

**Why.** Found in a smoke test against a stopped Redis, and it is the worst bug
class in this list because it manufactures the exact duplicate it was built to
prevent: the order, stock reservation and promo redemption all committed, the
enqueue then raised, the view returned **500**, the client retried, and the retry
came back `PROMO_EXHAUSTED` — the customer saw two failures for one successful
order.

A side effect that runs after commit is, by definition, reporting on work that
already succeeded. It must not be able to change the verdict.

**Cost.** A dropped enqueue is a lost notification, logged but not recovered.

**Known limitation.** The robust answer is a transactional outbox: write the
message to a table inside the same transaction and let a relay deliver it, so
delivery is at-least-once rather than best-effort. Worth building when
notifications become business-critical; right now they are informational and the
authoritative state is always in Postgres.
