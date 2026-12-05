# Field marketing (Ribdigi House)

Ribdigi House's own field team: accounts, territories, leads, visits, attendance, daily reports,
targets, performance and customer attribution. It belongs to the software owner. No customer company
can see it or create a field marketer.

## Where things are

| Who | Screen | API |
| --- | --- | --- |
| Field marketer (phone first) | `/field` | `/api/v1/field/...` |
| Software owner, super admin, platform admin | `/platform/field-marketing` | `/api/v1/platform/field-marketing/...` |

Platform support and platform finance do not get it. Marketers sign in on the **User** tab with the
username the owner gave them.

## Setting it up

1. Open **Field marketing → Marketing settings**: timezone, working hours and days (default
   Africa/Accra, 07:30–18:30, Monday to Saturday), location rules and how long positions are kept.
2. **Marketers → New marketer**: name, email, username, first password. The welcome email carries the
   username only; give the password to the person yourself.
3. Optionally create **Territories** and **Targets**.
4. The marketer signs in, reads the location notice and accepts it, then **Check in for work**.

## Access rules

- The role `field_marketer` is not a platform role. Its sign-in is limited to the field APIs, its own
  profile, notifications, sign-in security and privacy requests (`app/field_access.py`). Everything
  else answers **403** `FIELD_ONLY`, including routes added later.
- Every field route reads only the signed-in marketer's own records. Another marketer's record
  answers 404.
- A duplicate registration (same phone or email) is refused without showing whose lead it is. The
  same business name in the same district warns and can be confirmed.
- Sensitive actions are written to the audit log (module `field_marketing`), including every time an
  administrator opens someone's location trail.

## Location and privacy

- A position is saved when the marketer presses check in or check out (work or visit).
- Live sharing is separate and optional. The server accepts a position only when sharing is allowed
  by the owner, the notice is accepted, the marketer switched it on, they are checked in, and it is
  inside working hours. A banner with **Stop sharing** is on screen while it runs.
- Shared positions are deleted after 30 days, positions on attendance and visits after 365 days
  (both adjustable). The owner can also erase a marketer's positions. Shared positions are left out
  of backups.
- Doubtful positions are **flagged, not refused**: none, permission refused, rough, suspiciously
  perfect, old, impossible travel, far from the business, outside hours, very short visit.

## Limits to tell people about

- A position from a phone is a record, not proof that someone attended or that a visit happened.
  Mock-location apps exist; the flags catch only some of it.
- This is a web page. It cannot send a position while the phone is locked or the page is closed, so
  the live map shows how old each position is.
- There is no offline mode: registering and checking in need a connection.
- "Order nearest first" uses straight-line distance, not roads.
- Recording a paying customer is typed in by the owner. It changes no price, plan or commission.
  **Link company** ties it to the customer's account so paid invoices can be seen beside it.
- Performance score: supported visit 1, new lead 2, qualified lead 5, demonstration 8,
  conversion 30. A flagged or very short visit earns nothing.

## Operations

- Migration `20261205_0270` (parent `20261203_0252`). Other unmerged branches also add migrations on
  or after that parent (portal 0253/0254, enterprise 0260–0263, error log 0280): whichever merges second must
  re-point its `down_revision`, then check `alembic heads` shows one head.
- Run `alembic upgrade head`, then restart the API, `celery_worker` and `celery_beat`.
- Job `scan_field_marketing` runs every 15 minutes: closes forgotten check-ins, sends follow-up,
  missed-visit and report reminders once each, and deletes expired positions. Without Celery none of
  that happens.
- Maps load OpenStreetMap tiles.
- Attachments are stored in `MEDIA_DIR` (or S3); include it in file backups.

## Tests

`backend/tests/test_field_marketing.py` (SQLite, or Postgres with `TEST_DATABASE_URL`).
