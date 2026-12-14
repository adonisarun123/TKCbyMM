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

The simplest way to keep it running is a small always-on server: see [Host it on a server](#host-it-on-a-server).

## Host it on a server

`docker-compose.yml` runs two containers on a small Linux server: the app, and Cloudflare's `cloudflared`,
which connects out to Cloudflare so the team opens the app at an address such as
`https://radar.your-agency.com`. The server needs no open ports and no certificate of its own, and
Cloudflare Access asks everyone to sign in before a request reaches the app.

You need:

- **A Linux server that stays on.** A Google Compute Engine **e2-micro** VM is enough. It is in Google's
  free tier in us-west1, us-central1 and us-east1, with a standard persistent disk of up to 30 GB. Any VPS
  works too.
- **A domain on Cloudflare**, on any plan including the free one. The app gets a subdomain of it, such as
  `radar`.

### 1. Prepare the server

1. Create the VM with a current Ubuntu LTS image. On Google Cloud, change the boot disk type to
   **Standard persistent disk**, which is the one the free tier covers. Keep the external IP address: the
   server needs it to reach Google, the client sites and your mail server. It needs no firewall rules for
   HTTP or HTTPS.
2. An e2-micro has 1 GB of memory. Add a swap file so a large report can't run it out of memory:

   ```bash
   sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
   sudo mkswap /swapfile && sudo swapon /swapfile
   echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
   ```

3. Install Docker Engine and its Compose plugin with
   [Docker's instructions for Ubuntu](https://docs.docker.com/engine/install/ubuntu/) (install using the
   `apt` repository). Let your user run Docker, then sign out and back in:

   ```bash
   sudo usermod -aG docker $USER
   ```

4. Get the code:

   ```bash
   git clone https://github.com/adonisarun123/TKCbyMM.git keyword-radar
   cd keyword-radar
   ```

   If the repository is private, GitHub asks for your username and a personal access token as the password.

### 2. Set up Cloudflare

In the Cloudflare dashboard, in this order, so the address is protected before it goes live:

1. **Sign-in method.** Zero Trust > **Integrations** > **Identity providers** >
   **Add new identity provider** > **One-time PIN**. People then sign in with a code sent to their email.
   You can add Google here too.
2. **Access application.** Zero Trust > **Access controls** > **Applications** >
   **Create new application** > **Self-hosted and private**. Under **Add public hostname**, enter the
   subdomain (`radar`) and pick your domain. Add a policy with the action **Allow** and an **Include** rule:
   **Emails ending in** `@your-agency.com`, or **Emails** to list people one by one. Select
   **One-time PIN** among the application's identity providers, then **Create**.
3. **Tunnel.** **Networking** > **Tunnels** > **Create a tunnel**. Name it `keyword-radar` and select
   **Create Tunnel**. The page shows an install command: copy the long token after `--token`, but don't run
   the command. Keep the page open.

### 3. Configure and start it

1. On the server, create `.env` from `.env.example` (`cp .env.example .env`) and fill it in as you would on
   your computer, or copy the `.env` from your computer. Then set:
   - `CLOUDFLARE_TUNNEL_TOKEN` to the token from the tunnel page.
   - `APP_BASE_URL` to the new address, such as `https://radar.your-agency.com`, so links in emails work.
   - `APP_PASSWORD` only if you want a second sign-in, because Cloudflare Access already asks everyone to
     sign in.
   - If you use **Connect a Google account**, add `https://radar.your-agency.com/accounts/google/callback`
     to the OAuth client's authorized redirect URIs.

   Docker Compose reads `.env` too and treats `$` as the start of a variable, so put any value that
   contains `$` in single quotes.
2. To bring the domains, connected accounts and report history from your computer (skip this to start
   empty):
   1. Stop Keyword Radar on your computer. In its folder, copy the database with SQLite's backup, which
      also picks up changes not yet written to the main file:

      ```bash
      python -c "import sqlite3; c = sqlite3.connect('data/for-server.db'); sqlite3.connect('data/keyword_radar.db').backup(c); c.close()"
      ```

   2. On the server, run `mkdir -p ~/keyword-radar/data`. Copy the database there as `keyword_radar.db`,
      together with `data/secret.key` unless `APP_SECRET_KEY` is set: without that key, the Search Console
      accounts must be connected again. With the gcloud CLI, from your computer:

      ```bash
      gcloud compute scp data/for-server.db VM_NAME:~/keyword-radar/data/keyword_radar.db --zone=ZONE
      gcloud compute scp data/secret.key VM_NAME:~/keyword-radar/data/ --zone=ZONE
      ```

      Without the gcloud CLI, use the browser: on the **VM instances** page of the Google Cloud console,
      click **SSH** next to the VM. In the window that opens, click the upload icon, choose
      `data/for-server.db` and select **Upload Files**, then do the same for `data/secret.key`. Both land in
      your home folder on the server, so move them into place there:

      ```bash
      mv ~/for-server.db ~/keyword-radar/data/keyword_radar.db
      mv ~/secret.key ~/keyword-radar/data/
      ```

3. Start it:

   ```bash
   docker compose up -d --build
   docker compose ps
   ```

   Wait until the app's status shows `healthy`. `docker compose logs tunnel` should then show
   `Registered tunnel connection`.
4. Back on the tunnel page, select **Continue** once the tunnel shows as connected. On its **Routes** tab,
   choose **Add route** > **Published application**. Enter the same subdomain and domain as the Access
   application, with the **Service URL** `http://app:8000`, and select **Add route**.
5. Open `https://radar.your-agency.com`, sign in with the code Cloudflare emails you, and check the
   dashboard.
6. Stop the copy on your computer for good. Only one copy may run, or every scheduled report would run, and
   be emailed, twice.

### Day to day

- **Update:** `git pull`, then `docker compose pull` and `docker compose up -d --build`.
- **After changing `.env`:** `docker compose up -d` starts the app again with the new settings.
- **Logs:** `docker compose logs -f app`.
- **Back up**, which is safe while it runs. Then copy `data/backup.db` and `data/secret.key` off the server:

  ```bash
  docker compose exec app python -c "import sqlite3; c = sqlite3.connect('data/backup.db'); sqlite3.connect('data/keyword_radar.db').backup(c); c.close()"
  ```

- **From the server itself**, the app answers at `http://127.0.0.1:8000`, for example through
  `ssh -L 8000:127.0.0.1:8000 your-server` if Cloudflare is unreachable.

### Other ways to host it

**Behind your own HTTPS proxy** (Caddy, nginx or a load balancer) instead of Cloudflare: run the app
container on its own, set `APP_PASSWORD` so everyone signs in with `APP_USERNAME` and that password, and set
`APP_BASE_URL` to the address people open.

```bash
docker build -t keyword-radar .
docker run -d --restart unless-stopped -p 127.0.0.1:8000:8000 \
  --env-file .env -v $(pwd)/secrets:/app/secrets:ro -v $(pwd)/data:/app/data keyword-radar
```

**Cloud Run** is a poor fit as-is: it stops idle containers, which also stops the scheduler, and its disk is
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
