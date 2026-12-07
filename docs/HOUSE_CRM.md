# Ribdigi House CRM and WhatsApp

Ribdigi House's own CRM, at `/crm`. No company using the ERP can open it. Backend routes are
under `/api/v1/platform/crm/` and check three things: the account belongs to the Ribdigi House
workspace, its role is a CRM role, and that role holds the capability. A company administrator's
`*` permission does not count.

**Meta integration is not live.** The code follows the WhatsApp Cloud API and is tested against a
stand-in. It has not talked to Meta, and will not until the steps below are done.

## What is built

| Area | What it does |
|---|---|
| Access | Roles `crm_manager`, `crm_supervisor`, `crm_sales`, `crm_support`, `crm_engineer` (CRM only), plus the software owner, platform admin and platform support |
| WhatsApp | Connect one or more House numbers, encrypted token, signed webhook, duplicate and retry handling, delivery receipts, media, approved templates, 24-hour window, marketing consent, STOP/START |
| Inbox | Conversation list and filters, chat, internal notes, quick replies, attachments, assignment, status, priority, customer panel |
| Customers | House customers, prospects and ERP companies, number matching, duplicate refusal, merge |
| Leads | The field marketing pipeline (same records) as a board and table, with follow-ups |
| Tickets | The existing support desk, extended with customer tickets, reply and resolve deadlines, escalation, overdue alerts |

## What is not built

AI assistant and AI-to-human handoff, AI cost controls, quotations from the CRM, ERP company
support lookup and time-limited elevated access, campaigns, template drafting and submission,
automation builder, reports and staff performance, load testing. None of these has a menu entry.

Other limits:

- The webhook is processed in the request (database work only); failures are retried by the
  `house_crm_sweep` job, at most five times.
- Response targets are fixed calendar hours: urgent 1/4, high 4/24, normal 8/72, low 24/120
  (reply/resolve). They apply to tickets created or re-prioritised after deployment.
- Follow-ups belong to leads only, and are a list rather than a calendar.
- Lead stages and service names are fixed.
- The inbox asks for changes every 4 seconds; it does not use WebSockets.
- A ticket reply is not sent on WhatsApp. Send it from the inbox.
- Satisfaction is recorded by staff, not collected from the customer.
- No file upload on a CRM ticket, and no virus scan of WhatsApp files.
- CRM role names are accepted in the approval-role lists of company settings, as `field_marketer`
  already is. No company account can hold one, so such a level could never be approved.
- Numbers are connected by pasting IDs and a token (no Meta Embedded Signup).

## Meta setup

1. A verified Meta Business account and a Meta app with the WhatsApp product.
2. Add the Ribdigi House number to a WhatsApp Business Account. A number in use in the ordinary
   WhatsApp app has to be moved first; check Meta's current rules before moving it.
3. In Business settings create a system user, give it the app and the WhatsApp account, and make
   a token with `whatsapp_business_messaging` and `whatsapp_business_management`.
4. Set `WHATSAPP_APP_SECRET` and `WHATSAPP_VERIFY_TOKEN` in the server environment and redeploy.
5. In the CRM, **WhatsApp settings**, connect: WhatsApp Business Account ID, Phone Number ID,
   token.
6. In the Meta app, set the webhook callback to
   `https://<your domain>/api/v1/public/whatsapp/webhook`, enter the same verify token, and
   subscribe to `messages`.
7. Send a message to the number from a phone and answer it from the inbox. Only then is it live.
8. Create and get approval for message templates in WhatsApp Manager. The inbox lists approved
   ones.

`WHATSAPP_GRAPH_URL` (default `https://graph.facebook.com/v23.0`) sets the API version.

## Deployment

- Environment: the two variables above. Compose passes `.env` to the backend, worker and beat.
- Migration `20261206_0272` (after `20261205_0271`): `alembic upgrade head`. Unmerged branches
  carrying other migrations must be re-pointed before they are merged.
- Restart the Celery worker and beat, or the `house_crm_sweep` job does not run.
- The House workspace is the company with slug `platform` or `ribdigi-platform`.
- Rollback: redeploy the previous build. The new tables and columns can stay. `alembic downgrade
  20261205_0271` removes them **and every CRM conversation and customer**; take a backup first.

## Data and privacy

- CRM records are stored under the Ribdigi House workspace. Nothing is copied from company data;
  an ERP company is linked only when one company's own or administrator phone number matches.
- Tokens are encrypted and never returned to the browser. Set `SECRETS_ENCRYPTION_KEY`; changing
  keys without keeping the old one means reconnecting the numbers.
- CRM customers, conversations, messages and quick replies are in the House workspace backup.
  Connected numbers (credentials) and raw webhook events are not; reconnect after a restore.
- WhatsApp files are stored with other media and need the same server backup.
- Processed raw webhook events are deleted after 30 days. Conversations are kept until removed;
  Ribdigi House should decide a retention period and cover WhatsApp in its privacy notice
  (Data Protection Act, 2012, Act 843). This is not legal advice.
