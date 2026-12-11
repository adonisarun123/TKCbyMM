# Keyword Radar

An SEO and AEO monitor for agencies. Add each client domain once; the tool then pulls Google Search
Console data, crawls the site, builds keyword clouds and emails the team a prioritized list of what to fix.
Runs happen on a schedule per domain, or on demand with **Run now**.

What each report contains:

- **Where its queries rank**: how many queries sit at each position from 1 to 20, the line where page
  one ends, the striking-distance range (positions 8 to 20), and how many rank lower. The same scale
  marks each query's position in the tables, and the domains list shows each client's share on page one.
  Search terms link to Google's live results for them.
- **Keyword clouds**
  - *What people search*: query terms by impressions, with brand terms left out.
  - *What the site says*: the phrases the pages actually use.
  - *Searched, not on site*: search terms with impressions that never appear on any page.
- **Findings**, ranked by priority and impressions, each with advice on what to do:

| Category | Checks |
|---|---|
| SEO | Low click-through rate for the position, striking distance (positions 8-20), keyword cannibalization, content gaps |
| AEO | Question searches with no direct answer or FAQ schema on the ranking page, pages without structured data |
| Trend | Rising and declining queries against the previous period |
| Technical | Broken pages, unreadable sitemaps, ranking pages missing from the sitemaps, noindex pages in the sitemap, missing or duplicate titles, missing meta descriptions, missing or multiple H1s, thin content |

Findings can be downloaded as CSV for client reporting.

## Run it locally

You need Python 3.11 or newer.

Windows (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python run.py
```

macOS or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python run.py
```

Then open http://localhost:8000 and click **Load demo domain**. The demo uses a small fictional website and
sample Search Console data, so you can see a full report before connecting anything.

## Connect Google Search Console

Open the **Search Console** tab in the app and connect as many accounts as you need. There are two
kinds, and you can mix them:

| | Google account (sign in with Google) | Service account (JSON key) |
|---|---|---|
| Access | Every property that Google account can see, at once | Only the properties you add its email to |
| Best for | Several agency Google accounts that own client properties | One technical account shared across all properties |
| Setup | An OAuth client, once (below), then one click per account | A key file per service account, and a user added to each property |

Each domain's settings have a **Search Console account** picker. **Automatic** uses whichever connected
account can read the domain's property. Pick a specific account when more than one can read it.

Both start in the Google Cloud console, in your project: enable the **Google Search Console API**
under APIs & Services > Library.

### Google accounts: set up Google sign-in once

1. APIs & Services > **OAuth consent screen**. Choose **Internal** if every account you'll connect is in
   your Google Workspace. Otherwise choose **External**, add your app name and support email, and then
   **Publish app**. While an External app stays in *Testing*, Google ends each connection after 7 days.
   An unverified published app shows a "Google hasn't verified this app" screen at sign-in; for an
   internal agency tool, continue past it with Advanced.
2. APIs & Services > **Credentials** > Create credentials > **OAuth client ID** > *Web application*.
   Add the authorized redirect URI `APP_BASE_URL/accounts/google/callback`, for example
   `http://localhost:8000/accounts/google/callback`. Add one per address the app runs at.
3. Put the client ID and secret in `.env` as `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET`,
   then restart the app.
4. On the **Search Console** tab, click **Connect a Google account** and sign in. Repeat for each account.

The app asks for read-only Search Console access only. Removing an account in the app also revokes it at Google.

### Service accounts

1. IAM & Admin > Service Accounts > **Create service account** (it needs no project roles), then
   Keys > Add key > **Create new key** > JSON.
2. On the **Search Console** tab, under **Add a service account key**, upload the file.
3. For each client property in Search Console: Settings > Users and permissions > **Add user**, paste
   the service account's email (it ends in `iam.gserviceaccount.com`) and choose **Restricted**.
4. Click **Refresh** next to the account to update its property list.

A key file set in `GOOGLE_APPLICATION_CREDENTIALS` is still picked up: it is added as an account the
first time the app starts.

Property names: use `sc-domain:client.com` for a Domain property, or the exact URL such as
`https://www.client.com/` for a URL-prefix property. The domain form suggests every property your
connected accounts can read.

Sign-ins and keys are stored encrypted in the database. The encryption key comes from `APP_SECRET_KEY`
in `.env`; if that is empty, the app creates `data/secret.key`. Back that file up with the database,
and don't change `APP_SECRET_KEY` later, or connected accounts must be connected again.

## Set up email alerts (SMTP)

Fill in the `SMTP_*` lines in `.env`, restart, then use **Send test email** on the Settings page.

| Provider | Host | Port / security | Login |
|---|---|---|---|
| Google Workspace or Gmail | `smtp.gmail.com` | 587 / `starttls` | The mailbox address plus an [app password](https://support.google.com/accounts/answer/185833) |
| SendGrid | `smtp.sendgrid.net` | 587 / `starttls` | User `apikey`, password = your API key |
| Amazon SES | `email-smtp.<region>.amazonaws.com` | 587 / `starttls` | SES SMTP credentials |
| Your own mail server | your host | 587 / `starttls` or 465 / `ssl` | as configured |

Microsoft 365 is retiring password-based SMTP sign-in, so a transactional provider (SendGrid, SES,
Mailgun, Brevo) is the more reliable choice there.

Who gets email:

- **Automatic runs** email the domain's recipients according to its setting: always, only when there are
  high-priority issues, or never. Failed automatic runs are emailed too, unless the setting is *never*.
- **Manual runs** email only when you tick **Email the report** next to **Run now**.

## Add a client domain

**Domains > Add domain**, then fill in:

- **Site URL** and, optionally, one or more **sitemaps** (one per line). See [Sitemaps](#sitemaps) below.
- **Search Console property**: without one, the report covers the crawl only.
- **Brand terms**, so branded searches don't crowd the clouds and gap checks.
- **Schedule** (weekly or daily, at a set hour in `TIMEZONE`), **alert emails** and the email rule.
- **Thresholds**: the Search Console period, the page limit, the minimum impressions before a query can
  become a finding, and the word count below which a page counts as thin.

### Sitemaps

The crawler finds pages through sitemaps:

- **Where it looks.** It reads the sitemaps entered for the domain. If there are none, or none can be
  read, it uses those listed in robots.txt, then `/sitemap.xml`, `/sitemap_index.xml` and
  `/wp-sitemap.xml`. With no readable sitemap at all, it follows links from the site URL instead.
- **What it reads.** Sitemap indexes are followed to every child sitemap, including indexes nested
  inside indexes. Gzipped sitemaps (`.xml.gz`), plain-text sitemaps (one URL per line), and files with
  a byte-order mark or blank lines before `<?xml` all work. One run reads up to 1,000 sitemap files
  and 500,000 URLs.
- **Which pages it crawls.** When the sitemaps list more pages than **Max pages to crawl**, pages that
  get Search Console impressions are crawled first. The rest of the limit is shared evenly across all
  sitemaps, so a 20,000-post blog sitemap can't crowd out the service or product pages. The report
  says how many pages were listed and how many were crawled.
- **What the report shows.** A **Sitemaps** section lists every sitemap file read, as a tree, with its
  type, how many pages or child sitemaps it lists, and any error.
- **Two extra checks.** Sitemaps that can't be read are flagged, with the index that lists them. Pages
  that get search impressions but aren't in any sitemap are flagged too. That check only runs when
  every sitemap could be read, so it can't raise false alarms.

### When a site's firewall blocks the crawler

Some hosts put bot protection in front of a site: Vercel's Security Checkpoint, Cloudflare challenges,
Sucuri and others. They answer the crawler with a challenge page instead of the content, so neither the
sitemap nor the pages can be read. The tool recognises this, stops after the first blocked request,
and reports a single **Crawler blocked** finding. It skips the checks that need page content rather than
reporting every page as broken or every search term as missing. Search Console data is unaffected.

To let the crawler in on a site you manage:

1. Put a secret header in `.env`, for example
   `CRAWLER_HEADER=X-Keyword-Radar: <a long random value>`, and restart the app.
2. On **Vercel**: open the project's **Firewall**, and add a custom rule that matches that request header
   and value with the action **Bypass**. If **Attack Challenge Mode** was left on, turning it off also
   lets the crawler in.
3. On **Cloudflare**: Security > WAF > create a custom rule matching the header, with the action **Skip**.
4. Run the domain again.

Allowlist by the secret header rather than by user agent, since anyone can copy a user agent.

## Where the numbers come from

- **Clicks, impressions, CTR and average position** are the property's own totals from Google, for the
  dates shown under the tiles. In Search Console, open Performance, choose **Date > Custom** with those
  dates, and the numbers match. Like that report, they include Google's preliminary data for the most
  recent days. The arrows compare with the same number of days just before.
- **Top queries and the keyword clouds** use Google's per-query data. Google leaves out searches it keeps
  private (rare or personal queries), so query-level numbers add up to less than the totals. The report
  says what share of clicks and impressions the named queries cover.
- **Top pages** use Google's per-page data, which includes those private searches.
- **The query and page checks** (low CTR, cannibalization and the like) use Google's query-by-page data.

Reports made before this change added up query-level data for the totals, which understated them.
Run a domain again to get the correct figures.

## Keep it running for the team

The scheduler runs inside the app, so automatic runs happen only while the app is running. Run **one**
process only: a second copy would schedule every job twice.

If a run falls due while the app is stopped or the computer is asleep, it isn't lost. The app checks at
startup and every 10 minutes, and starts any scheduled run that was missed, so the report still goes out,
just late. Only the latest missed run for each domain is made up, and a schedule you change or switch on
starts from its next due time. The run log says when a run was a catch-up.

The dashboard shows a **Setup needed** box while something would stop scheduled reports from reaching
anyone: email not set up, a domain with no alert emails, or a site whose firewall blocks the crawler.

The simplest option is a small always-on server, such as a Google Compute Engine `e2-small` VM or any VPS,
running the Docker image:

```bash
docker build -t keyword-radar .
docker run -d --restart unless-stopped -p 8000:8000 \
  --env-file .env -v $(pwd)/secrets:/app/secrets:ro -v keyword-radar-data:/app/data keyword-radar
```

Before you put it on a server:

- Set `APP_PASSWORD`. Everyone signs in with `APP_USERNAME` and that password.
- Put it behind HTTPS (a reverse proxy such as Caddy or nginx, or a load balancer).
- Set `APP_BASE_URL` to the address people will open, so links in emails work.

Cloud Run is a poor fit as-is: it stops idle containers, which also stops the scheduler, and its disk is
temporary. To use it anyway, set the minimum instances to 1 with CPU always allocated, and point
`DATABASE_URL` at Cloud SQL Postgres (`pip install "psycopg[binary]"`, then
`DATABASE_URL=postgresql+psycopg://user:pass@host/dbname`).

## How it works

```
app/
  main.py            web pages and routes
  scheduler.py       one cron job per domain (APScheduler)
  pipeline.py        a run: Search Console -> crawl -> clouds -> findings -> email
  accounts.py        connected Search Console accounts, and which one each domain uses
  crypto.py          encryption for stored sign-ins and keys
  sources/google_auth.py  Google sign-in (OAuth) and service account credentials
  sources/gsc.py     Search Console API (read-only scope)
  sources/crawler.py sitemaps and sitemap indexes, page selection, robots.txt, page fetch and on-page extraction
  analysis/          tokenizing, keyword clouds, findings rules
  notify/email.py    SMTP
  demo.py            the fictional demo site and data
  templates/, static/
```

Data is stored in `data/keyword_radar.db` (SQLite). Every run keeps its pages, query rows, clouds and
findings, so older reports stay available from the **Report** picker.

The crawler identifies itself with `CRAWLER_USER_AGENT`, follows robots.txt, fetches 4 pages at a time
and pauses between requests (`CRAWL_DELAY_SECONDS`). If a client's firewall or Cloudflare blocks it,
allowlist that user agent.

## Next phases

- **Competitors**: add competitor domains per client and compare their clouds with the client's.
- **Content briefs**: draft a brief for each content gap with Claude and push it to your task tool.
- **AEO visibility**: run a fixed set of buyer questions through AI answer engines and track mentions,
  citations and share of voice.
- **AI crawler access**: check robots.txt and server logs for GPTBot, ClaudeBot, PerplexityBot and others.
