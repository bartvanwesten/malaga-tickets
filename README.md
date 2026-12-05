# Málaga tickets

Checks [entradas.malagacf.com](https://entradas.malagacf.com/?idioma=EN&act=1) every 5 minutes
(GitHub Actions) and emails when a new match goes on sale. The weekend we're after is
**Málaga – Real Betis, matchday 25, 19–22 Feb 2027**: that match gets an alarm mail, plus mails when
its stands sell out or it disappears. The Málaga checks stop after that weekend (23 Feb 2027).

The same check also watches **Union Saint-Gilloise** (Brussels) for **Union – Antwerp, weekend of
16–18 Apr 2027**, through [ticketing.rusg.brussels](https://ticketing.rusg.brussels/), until
19 Apr 2027. When both clubs have news in one check, it goes out as one mail
(*Málaga + Union: …*). Union mails carry a short note on how Union sells tickets (members first,
open sale a week before, verified account) with links.

What gets mailed:

| Mail | To | When |
|---|---|---|
| Welcome (*staat aan*) | `MAIL_TO` | first run per club (and `test` mode) |
| New match online (*Nieuw online*) | `MAIL_TO` | any new event on the Málaga site |
| Betis (*Betis-kaarten online* / *Update … Betis*) | `MAIL_TO` | Betis appears, changes, sells out, or disappears |
| Union (*Nieuw online bij Union*) | `MAIL_TO` | a new home, European or cup match in Union's shop, and again when it gets a box on the shop's public front page; *Antwerp-alarm!* in front for Antwerp |
| Waiting room (*Wachtrij*) | `MAIL_TO` | the Málaga site queues visitors (big sale), once a day |
| Weekly status | `STATUS_TO` | Mondays from 09:00, with checks done vs. expected and the longest gap. **No Monday mail = something's broken** |
| Gap (*Onderbreking*) | `STATUS_TO` | a check finds the previous one was more than 45 minutes ago |
| Failing / recovered | `STATUS_TO` | after 12 failed checks in a row (~1 hour; a crash counts too), and when it works again; counted per club |

Every mail has the season so far (when each home match went online, how many days before kick-off,
when stands sold out) and a prediction for when Betis tickets appear, from the median lead time.

`data/state.json` holds what's been seen; `data/history.jsonl` logs every change (new, removed,
kick-off moved, stand sold out, price change, gaps), for working out the pattern afterwards.
`data/missing-list.html` keeps the last listing page that had no match list (on 2 Dec 2026 the
site showed such a page for an hour before Barcelona went on sale), to see what the club shows then.

## Keeping it running

GitHub runs `schedule` triggers best-effort. In Oct–Nov 2026 a `*/10` cron fired only 4–5 times a
day, every run "succeeded", and Athletic Club went on sale during an 8-hour gap without a mail.
So the checks no longer hang on cron:

- **Relay.** A check run loops for ~5.5 hours, checking every 5 minutes, then hands over. At its
  start it queues its successor via `workflow_dispatch`, which GitHub starts promptly; the
  `check` concurrency group makes that one wait until this one ends. A final step re-queues if
  no successor is waiting. The hourly cron is only a backup that restarts the relay.
- **Gap alert.** Each check stores its time; the next one mails if more than 45 minutes passed.
- **Heartbeat (optional, recommended).** With `HEALTHCHECK_URL` set, each check pings it (and
  `/fail` on failure). [healthchecks.io](https://healthchecks.io) then mails you when the pings
  stop, the one failure the script itself can't report: nothing running at all.
- **Layout safety net.** Event links on the listing (`…-YYYYMMDD-HHMM`) that no card accounts for
  still count as events, named from the link, so a markup change can't hide a match.

State is committed at once when a mail went out or something changed, otherwise hourly and at
hand-over. Manual `test` / `dry-run` / `status` runs work alongside the loop and change nothing.

## How the sites work

**Málaga.** Koobin ticketing. Each request bounces through a waiting room (`queue.koobin.com`) that
sets a cookie; with a cookie jar the redirect passes instantly. When it really queues, the scraper
reports that instead. Sometimes Koobin serves the waiting room page (*Cua virtual*) on the listing
address itself (3–4 Dec 2026); that counts as the waiting room too, not as a failure. The grid lists
one `gFitxaGen_<id>` card per event; each match page lists the stand areas with AVAILABLE / SOLD OUT
and the (dynamic) price.

**Union.** Roboticket shop; buying needs a login, but three things are public. The product list per
shop category (`POST /MainPageCategory/GetActiveCategories`) gets a new product id when the club
puts a match in the shop; past matches stay in it for months, so only new ids count. Away trips,
youth and membership are skipped. Each product's name comes from
`/Stadium/GetPixelViewContentData?eventId=<id>`. The front page for visitors who aren't logged in
is a static layout file with one box per product: in Dec 2026 the home matches had none and the
away match in Lyon had one, so a box most likely means everyone can see (and buy) the match. The
shop doesn't say who may buy, so the first mail most likely marks the members' presale. Union's
news page posts ticket news only for cup and European matches, so it isn't used. The
[calendar](https://rusg.brussels/en/calendar) gives the date and kick-off of Union – Antwerp, read
hourly; a kick-off at midnight UTC is its placeholder for "not fixed yet".

## Setup

Repository secrets:

- `MAIL_TO`: comma-separated recipients
- `STATUS_TO`: who gets status and failure mails
- `SMTP_USER`, `SMTP_PASSWORD` (and optional `SMTP_HOST`, `SMTP_PORT`, default Gmail 587): a Gmail
  address with an [app password](https://myaccount.google.com/apppasswords) (needs 2-step
  verification). Without these the mail goes via `RESEND_API_KEY`, which (without a verified domain)
  only reaches the Resend account owner, so only `STATUS_TO` gets it, with a warning.
- `HEALTHCHECK_URL` (optional): the ping URL of a healthchecks.io check with period 5 minutes and
  grace 30 minutes.

Current setup: Resend only, `MAIL_TO` = `STATUS_TO` = Bart, and an Outlook.com inbox rule forwards
mails from `onboarding@resend.dev` whose subject includes *staat aan*, *Nieuw online*, *Betis*,
*Wachtrij* or *gestopt* to the other two. Status, gap and failure mails aren't forwarded.
`onboarding@resend.dev` should be a safe sender: a rule doesn't forward what lands in Junk.

Actions → Check → Run workflow: `test` sends the welcome mail, to check delivery; `check` starts
the relay if it ever stopped.

Locally: copy `.env.example` to `.env`, then `uv run python -m malaga.main --dry-run`; tests: `uv run pytest`.
