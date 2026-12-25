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
| Access | Roles `crm_manager`, `crm_supervisor`, `crm_sales`, `crm_support`, `crm_engineer`, `crm_marketing` (CRM only), plus the software owner, platform admin and platform support |
| WhatsApp | Connect one or more House numbers, encrypted token, signed webhook, duplicate and retry handling, delivery receipts, media, approved templates, 24-hour window, marketing consent, STOP/START |
| Inbox | Conversation list and filters, chat, internal notes, quick replies, attachments, assignment, status, priority, customer panel |
| Customers | House customers, prospects and ERP companies, number matching, duplicate refusal, merge |
| Leads | The field marketing pipeline (same records) as a board and table, with follow-ups |
| Tickets | The existing support desk, extended with customer tickets, reply and resolve deadlines, escalation, overdue alerts |
| Quotations | The ERP's own quotation engine in the House workspace; PDF; send on WhatsApp; accept, reject, turn into a draft sales order |
| ERP companies | Find a company, support facts, and approved time-limited sign-in help |
| Templates | Draft, submit to Meta, sync, status updates from Meta's webhook |
| Campaigns | Segment, preview, second-person approval, schedule, pause, cancel, results |
| Automation | Rules: ten triggers, conditions, up to five actions, log and retries |
| Reports | Sales, money, support, WhatsApp, marketing and staff figures by date and person |

## What is not built

Phone calls. The AI receptionist answers WhatsApp text messages only.

## AI receptionist

CRM tab **AI receptionist** (capability `settings`). Code: `house_receptionist.py`, migration
`20261225_0274`. It has not talked to the real Claude API or to Meta; both are stand-ins in
`tests/test_house_receptionist.py`.

**Set up.** Put `ANTHROPIC_API_KEY` in the server environment and redeploy (API, worker and beat).
Write the facts it may use in the tab, try it in **Try it**, add to the privacy notice that
WhatsApp messages are processed by Anthropic, then switch it on. `RECEPTIONIST_MODEL` changes the
model (default `claude-opus-5-6`; `claude-sonnet-5-6` costs about half. Haiku is not supported:
the request asks for server-side refusal fallbacks). It is separate from `AI_ENABLED`.

**Behaviour.** It answers from the written facts and the active billing plan prices. Its first
reply in a chat says it is automated. It saves a name and business where staff left them empty; a
demonstration request becomes a lead and a follow-up for the person who switched it on. It hands
over (and stops for that chat) when unsure or asked, on a file, picture or voice note, at a limit,
or when the AI or WhatsApp fails. A staff reply or assignment stops it too; staff can turn it back
on in the chat panel. It does not answer STOP/START, messages older than 15 minutes, or anything
received before it was switched on. It reads no company's data.

A chat with a sales or support owner, or assigned to someone, starts with the AI off. Chats it
answers still show as *Not answered yet* until a person replies. **An automation rule that sends a
template on "A WhatsApp message arrives" sends as well as the AI reply**: switch such a rule off
while the receptionist is on.

**Cost.** One request per message taken up, at most the two daily limits. The tab shows tokens for
30 days; Anthropic bills them. Messages sent in a quick burst get one reply.

## Rules worth knowing

**Who may do what.** Quotations: owner, platform admin, CRM manager, sales representative (a
representative sees only their own). Company lookup: support roles and managers. Asking for access:
owner, platform admin, platform support, supervisor, engineer. Approving it: owner, platform admin,
CRM manager, supervisor. Campaigns and templates: owner, platform admin, CRM manager, marketing
manager. Approving campaigns and switching rules on: owner, platform admin, CRM manager. Money in
reports: owner, platform admin, CRM manager.

**Support access** is not a sign-in as the company. It allows only: see set-up (modules, stores,
warehouses), see user accounts and sign-in problems, unlock an account. A second person approves
(the software owner may approve their own, because there may be nobody else). It lasts at most four
hours. Each action is recorded against the request and in the company's own audit log, and the
company's administrators are told when it starts. **The company is told, not asked**: if Ribdigi
House should need their consent first, that step still has to be built.

**Quotations.** A "service" is an ordinary ERP product in the category *CRM services*, with no
stock. Quotations and sales orders work; **posting a sales invoice for a service line fails for
lack of stock**, because the ERP has no non-stock item. "Viewed" is shown only when WhatsApp
reports the message read.

**Campaigns.** People who opted out are never included; marketing templates also need consent.
Both are checked again at sending. At most 10,000 people, 60 a minute per campaign. If Meta limits
the rate it waits; if Meta holds messages for quality it pauses. When a worker stops part way and
it cannot know whether a message left, it is not sent again. Replies and opt-outs count within 7
days; new leads and accepted quotations within 30 days; one person in two campaigns counts in
both. Cost is billable messages times the price you type in.

**Templates** written in the CRM have a text heading, body and footer. One with a picture or file
heading is made in WhatsApp Manager and synced.

**Automation** is separate from the ERP's company automation rules (`automation.py`). A rule acts
only on events after it is switched on (looking back at most 48 hours), once per event, never on
records another rule made, with its author's current permissions. Changing a rule switches it off.
A rule that sends messages must be switched on by someone other than its author (the software owner
excepted). *Subscription about to end* applies to everyone already inside the window when switched
on. Ticket triggers see tickets filed in the CRM, not those companies raise inside the ERP (the
Tickets tab and reports include both).
Working hours in the condition are Monday to Friday, 8 to 5, House time.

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
- Quotations have no "send for approval" step inside the CRM.
- The CRM's own reads are limited to 900 a minute per office address, about forty people at once.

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
   subscribe to `messages` and `message_template_status_update`.
7. Send a message to the number from a phone and answer it from the inbox. Only then is it live.
8. Create and get approval for message templates in WhatsApp Manager. The inbox lists approved
   ones.

`WHATSAPP_GRAPH_URL` (default `https://graph.facebook.com/v23.0`) sets the API version.

## Deployment

- Environment: the two variables above. Compose passes `.env` to the backend, worker and beat.
- Migrations `20261206_0272` and `20261207_0273` (after `20261205_0271`): `alembic upgrade head`. Unmerged branches
  carrying other migrations must be re-pointed before they are merged.
- Restart the Celery worker and beat, or the `house_crm_sweep` job does not run.
- The House workspace is the company with slug `platform` or `ribdigi-platform`.
- Rollback: redeploy the previous build. The new tables and columns can stay. `alembic downgrade
  20261205_0271` removes them **and every CRM record**; take a backup first.

## Load test

`python -m loadtest.house_crm` (local API and throwaway database only; see its header). Measured on
7 December 2026 on a Windows development PC, two API workers, Postgres and Redis in Docker, 20,000
customers and 200,000 messages, Meta replaced by a local stand-in, rate limits on:

| Work | Typical (p50) | Slowest 5% (p95) |
|---|---|---|
| Incoming message (800 in a burst, 1 in 5 repeated) | 0.19 s | 0.92 s |
| Inbox check, list, open chat (25 agents, 90 s) | 0.04 s | 0.06 s |
| Reply (10 at once) | 0.64 s | 1.15 s |
| Reply (25 at once) | 2.3 s | 3.1 s |
| Management report | 1.9 s | 2.0 s |

All 640 distinct messages were stored once; no request failed. A campaign pass sends 60 messages
in about 3 s. These are not production figures: Meta's real response time adds to replies, and the
server differs. One earlier run, before two bottlenecks were fixed, had 3 of 60 replies that never
completed; the cause was not established and it did not recur in 160 later replies.

## Data and privacy

- CRM records are stored under the Ribdigi House workspace. Nothing is copied from company data;
  an ERP company is linked only when one company's own or administrator phone number matches.
- Tokens are encrypted and never returned to the browser. Set `SECRETS_ENCRYPTION_KEY`; changing
  keys without keeping the old one means reconnecting the numbers.
- CRM customers, conversations, messages, quick replies, quotation links, support access records,
  templates, campaigns and rules are in the House workspace backup.
  Connected numbers (credentials) and raw webhook events are not; reconnect after a restore.
- WhatsApp files are stored with other media and need the same server backup.
- Processed raw webhook events are deleted after 30 days. Conversations are kept until removed;
  Ribdigi House should decide a retention period and cover WhatsApp in its privacy notice
  (Data Protection Act, 2012, Act 843). This is not legal advice.
