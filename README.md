# SmartSpend

**Spend smart. Save better.**

SmartSpend is a full-stack personal finance and smart shopping web application built with **Python (Flask)**, **SQLite / PostgreSQL (Neon)**, **HTML5/CSS3/JavaScript**, **Chart.js**, and **Lucide Icons**. It helps students and everyday users track income and expenses, manage budgets and savings goals, split shared bills, export reports, compare nearby/online shopping options, and query their own financial data via an AI assistant and Meta WhatsApp Cloud API.

> **Live Demo:** [https://smartspent-9n6c.onrender.com](https://smartspent-9n6c.onrender.com)
> *(Hosted on Render's free plan — the first load may take a few seconds while the instance wakes up.)*

---

## Screenshots

> Replace these placeholder paths with your own screenshots stored under `docs/screenshots/`.

| Dashboard | Analytics & Budgets |
| :---: | :---: |
| ![SmartSpend Dashboard placeholder](docs/screenshots/dashboard.png) | ![SmartSpend Analytics placeholder](docs/screenshots/analytics.png) |

| Smart Shopping (Map & Online Comparison) | Settings & WhatsApp Integration |
| :---: | :---: |
| ![SmartSpend Smart Shopping placeholder](docs/screenshots/shopping.png) | ![SmartSpend Settings placeholder](docs/screenshots/settings.png) |

---

## Features

All financial numbers are calculated from the authenticated user's real database records — zero hardcoded balances and zero simulated external API results.

### Core Finance & Tracking
- **Public Landing Page:** Distinct dark brand-blue neumorphic landing page on `/` for logged-out visitors with a CSS-only layout preview, feature grid, 3-step "How it works" section, **Log in**, **Get Started**, and **Try Demo** actions. Logged-in users go straight to the Dashboard.
- **Isolated Demo Account:** One-click `POST /demo` button creates a fresh isolated sample account per visitor (`users.is_demo = 1`) with realistic sample transactions, budgets, and goals. Outbound email, WhatsApp, Gemini, and SerpApi calls are strictly disabled for demo accounts. Stale demo accounts can be removed with `flask --app run cleanup-demos`.
- **Authentication & Security:** Register, login, logout, password visibility toggle, Werkzeug password hashing, session-based per-session CSRF protection (`hmac.compare_digest`), baseline security headers, and strict per-user data isolation on every query and API route.
- **Dashboard:** Live Total Balance, Total Income, Total Expenses, Monthly Savings & Savings Rate cards, **Pocket Money Mode** (`remaining budget / days left` including today, handling no-budget and overspent states), Chart.js visualizations (Income vs Expenses, Expense Category Breakdown with Month/All toggle, Monthly Spending & Net Savings trend), Budget Progress, Savings Progress, Recent Transactions, Smart Insights (separating **Calculated Facts** from **Suggestions**), and a Quick Add Transaction modal.
- **Income, Expenses & Transactions:** Full CRUD, search, filtering (category/source, payment method, date range), sorting, and custom expense category creation/deletion (historical transaction labels are snapshotted so deletes never corrupt history).
- **UPI Screenshot Scan & CSV Import (`/transactions/import`):**
  - *UPI Screenshot Scan:* Runs **Tesseract.js 100% locally in the browser** — images are **never uploaded to or stored on the server**. Extracts amount, date, direction (`income`/`expense`), merchant/payee, and UTR/ref hints into an editable review table.
  - *CSV Import:* Auto-detects flexible headers (Date, Description/Narration, Amount or Debit/Credit, Type, Category, Payment Method, Notes), multiple date formats (`YYYY-MM-DD`, `DD/MM/YYYY`, `DD-MM-YYYY`, `DD MMM YYYY`), INR symbols, and validates every row explicitly (max 200 rows / 512 KB).
  - *Safety:* Saves **only** after explicit confirmation, flags and skips duplicates (both existing DB rows and intra-batch duplicates), enforces custom-category ownership, and syncs budget threshold alerts.
- **Budgets:** Overall monthly and category-wise budgets with duplicate-scope protection, exact `Decimal` math, **Pocket Money Mode** safe daily spend, **"Can I Buy This?"** impact checker (`POST /api/budgets/can-i-buy`) showing effect on category and overall budgets, progress bars, and deduplicated threshold alerts at **80%+ usage** and **exceeded (> 100%)**.
- **Analytics:** Custom date-range filter with quick presets, period KPIs (including Highest Spending Category), previous-month comparison, monthly income/expense/net charts, category pie chart, and Monday-start weekly spending chart.
- **Savings Goals:** Multiple named goals with target amount, optional target date, individual contributions, progress bars, Goal Reached status, and **`monthly amount needed`** (remaining ÷ months left, rounded up via `ROUND_CEILING`, with `overdue`, `due today`, `due soon`, and `no deadline` states).

### Planning, Sharing & Reports
- **Recurring Expenses:** Daily, weekly, monthly (anchor-day safe across Feb/30-day months), and yearly (leap-day safe) schedules; edit, pause, resume, cancel, or delete; hard duplicate prevention via `UNIQUE(recurring_id, due_date)`; upcoming payment reminders; and processed occurrence history.
- **Split Expenses:** Expense groups, participants, equal splits (paise-exact remainder distribution) and custom share validation, net balances, greedy **Who Owes Whom** transfer suggestions, and Pending/Settled settlements.
- **Financial Calendar:** Month, week, and day views with real income/expense totals, upcoming active recurring payment projections, selected-date details, and quick-add pre-filled for that date.
- **PDF & Excel Reports:** Monthly or custom date-range in-memory exports:
  - **PDF (ReportLab):** Embeds a Unicode font supporting the `₹` symbol (`U+20B9`) with totals, savings, category breakdown, budget summary, and transactions.
  - **Excel (OpenPyXL):** Multi-sheet workbook (`Summary`, `Transactions`, `Categories`, `Budgets`) with spreadsheet formula-injection sanitization.

### Smart Tools & Integrations
- **Smart Shopping:**
  - *Voice Search:* Web Speech API (`en-IN`, `mr-IN`, `hi-IN`) shows the recognised query before searching and gracefully handles unsupported browsers, denied permissions, and silence.
  - *Nearby physical stores:* Leaflet map with OpenStreetMap Overpass API (`node` + `way` selectors, `2 km` default radius, `20`-result cap, grocery/vegetable tags covering `greengrocer`, `supermarket`, `convenience`, `general`, and `marketplace`), retry-once + official OSM wiki backup mirrors, TTL caching, exact Haversine distance, OSM directions, ODbL attribution, and a **Search on Google Maps** link when nothing is found. Shows `Rating unavailable` and `Price unavailable` honestly.
  - *Online comparison:* SerpApi Google Shopping India (`gl=in`, `hl=en`), image/price/seller/rating/safe-URL links, sorting, TTL cache, and per-user rate limiting. Uses honest `SerpApi Listing` and `Unavailable` labels (no misleading merchant-verified badge) and shows `Not connected` when `SERPAPI_API_KEY` is unset.
  - *Price Watch:* Save a target price on an online listing, run **Check price now** or schedule `POST /api/cron/price-watches` (CSRF-exempt, protected by `PRICE_WATCH_CRON_SECRET`), match the **exact same product and seller only**, cap & cache SerpApi calls, and send in-app + email drop alerts once per drop.
  - *Smart Recommendations:* Nearest physical store, lowest listed online price, highest-rated online option, and a transparent best-value score (`60%` price + `40%` rating) across online listings with both fields.
- **PWA Install Support:** Web App Manifest (`manifest.json`), generated PNG icons (`192x192`, `512x512`, `maskable`, `apple-touch-icon`), optional `Install` button hook (`beforeinstallprompt`), offline fallback page (`/static/offline.html`), and a root-scope service worker (`/sw.js`) that caches **only** an explicit allowlist of public static assets — **never** private pages, API responses, or user data.
- **AI Financial Assistant:** Uses the official **`google-genai`** SDK from the backend with an **anonymous numeric-only summary** (never email, full name, password hash, or other users' data). Falls back transparently to a rule-based calculation engine when `GEMINI_API_KEY` is missing or the API fails. Protected by CSRF, input length limits, and per-user rate limiting.
- **Meta WhatsApp Cloud API (Alerts, One-Tap Connect & Chat Webhook):**
  - *Settings (`/settings#whatsapp-section`):* One-tap **Connect WhatsApp** `wa.me` link (10-minute single-use code linked only when the user sends the message), or manual phone link (E.164 normalization) with hashed 6-digit OTP verification (with expiry and attempt cap), explicit opt-in gate, per-notification toggles (`daily_summary`, `budget_80`, `budget_exceeded`, `recurring_reminder`), manual **Send Today's Summary Now** button, **Disconnect WhatsApp**, and masked delivery status log.
  - *Template alerts:* Wired into budget 80%/exceeded sync, recurring reminders, and `flask --app run send-daily-summaries`, using atomic `UNIQUE(user_id, dedup_key)` deduplication.
  - *Chat bot webhook (`/webhooks/whatsapp`):* `GET` verification handshake (`WHATSAPP_VERIFY_TOKEN`), `POST` raw-body `X-Hub-Signature-256` HMAC verification (`WHATSAPP_APP_SECRET`, CSRF-exempt), duplicate `wamid.*` suppression, per-phone rate limit, message-length cap, strict linked + verified + opted-in gate, reuse of the existing AI assistant (plain-text short replies), and a **`STOP`** opt-out command.
- **In-App Notification Center:** All/Unread/Read filtering, mark read/all read, delete/clear, unread badges, **IST (`Asia/Kolkata`) display while storing UTC** in the database, clear category-name / `overall` budget scope wording, and a live user-scoped WhatsApp status card linking to Settings.
- **Settings & Password Reset:** Profile update, password change, currency (`INR` default, `USD`, `EUR`, `GBP`), date format (`YYYY-MM-DD`, `DD/MM/YYYY`, `MM/DD/YYYY`, `DD MMM YYYY`), theme (`Dark Navy`, `Midnight Slate`, `Light Studio`), and one-time expiring SHA-256 password reset tokens delivered via **Brevo HTTPS API** (for Render) or **SMTP** fallback.

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend** | Python 3, Flask, Werkzeug, python-dotenv, Requests |
| **Frontend** | HTML5, CSS3, Vanilla JavaScript, Chart.js, Lucide Icons, Leaflet, Tesseract.js (CDN, client-side OCR), Web Speech API, PWA Manifest & Service Worker |
| **Database** | SQLite (local development) / PostgreSQL on Neon (production via `DATABASE_URL` + `psycopg[binary]`) |
| **Reports** | ReportLab (PDF with Unicode `₹` font), OpenPyXL (Excel) |
| **External APIs** | Google Gemini (`google-genai`), OpenStreetMap Overpass API, SerpApi (Google Shopping India), Meta WhatsApp Cloud API (`v27.0`), Brevo Transactional Email API / SMTP |
| **Deployment & Testing** | Gunicorn, Render (Web Service) + Neon (PostgreSQL), pytest (101 passed, 1 optional live-Postgres skipped) |

---

## Project Structure

```text
SmartSpent/
├── app/
│   ├── __init__.py              # App factory, security headers, ProxyFix, CSRF, IST & currency filters
│   ├── config.py                # Dev, Production, and hermetic Testing configs
│   ├── constants.py             # Categories, sources, currencies, themes, date formats, nav items
│   ├── db.py                    # SQLite + PostgreSQL adapter, migrations (v1–v9), default seeding
│   ├── schema.sql               # Local SQLite schema
│   ├── schema_postgres.sql      # Idempotent PostgreSQL schema (Render / Neon)
│   ├── security.py              # CSRF tokens, login_required, validation helpers
│   ├── routes/                  # auth, dashboard, transactions, budgets, savings, analytics,
│   │                            # recurring, splits, calendar, reports, assistant, shopping,
│   │                            # notifications, settings, webhooks, pages (/sw.js)
│   ├── services/                # finance, budgets, savings, analytics, recurring, splits,
│   │                            # calendar, reports, assistant, shopping, price_watch,
│   │                            # import_tx, demo, whatsapp, email_service, notifications
│   ├── static/                  # css/, js/, icons/, manifest.json, offline.html, sw.js
│   └── templates/               # Jinja2 templates for landing, auth, and all 15 sidebar sections
├── tests/                       # conftest.py + 16 test modules (102 tests total)
├── .env.example                 # Variable template (no real secrets)
├── .gitignore
├── requirements.txt
└── run.py                       # Local dev & Gunicorn entry point
```

---

## Local Setup

1. **Create and activate a virtual environment** (Windows PowerShell):
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   ```

2. **Install dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```

3. **Configure environment variables:**
   ```powershell
   Copy-Item .env.example .env
   ```
   Set a strong random `SECRET_KEY` in `.env`. Leave `DATABASE_URL` empty to use local SQLite (`instance/smartspend.db`).

4. **Run the app:**
   ```powershell
   python run.py
   ```
   Open `http://127.0.0.1:5000`. Tables and default categories are created automatically and idempotently on startup.

5. **Useful CLI commands:**
   ```powershell
   flask --app run init-db                # Initialize schema & seed default categories
   flask --app run migrate-db             # Apply unapplied migrations safely
   flask --app run send-daily-summaries   # Send opted-in WhatsApp daily summaries
   flask --app run cleanup-demos          # Remove stale demo accounts older than 24h
   ```

6. **Run the automated test suite:**
   ```powershell
   pytest -v
   ```
   Tests use a hermetic `TestingConfig` (clearing `DATABASE_URL` and all external API keys from `.env`) so they never touch a live database or external service. To optionally run the single live Postgres query test, set `TEST_DATABASE_URL` (never `DATABASE_URL`).

---

## Environment Variables (Names Only)

See `.env.example` for the template. Never commit `.env` or real secrets.

- **Core Flask & Database:** `FLASK_ENV`, `FLASK_DEBUG`, `PORT`, `SECRET_KEY`, `SESSION_COOKIE_SECURE`, `DATABASE_URL`, `DATABASE_PATH`, `APP_BASE_URL`, `TEST_DATABASE_URL` *(optional, tests only)*
- **AI Financial Assistant (Gemini):** `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_TIMEOUT_MS`, `ASSISTANT_RATE_LIMIT_PER_MIN`
- **Smart Shopping (Overpass, SerpApi & Price Watch):** `SERPAPI_API_KEY`, `OVERPASS_API_URLS`, `OVERPASS_USER_AGENT`, `OVERPASS_TIMEOUT_SECONDS`, `OVERPASS_CACHE_TTL_SECONDS`, `SHOPPING_CACHE_TTL_SECONDS`, `SHOPPING_RATE_LIMIT_PER_MIN`, `PRICE_WATCH_CRON_SECRET`, `PRICE_WATCH_MAX_CHECKS_PER_RUN`, `PRICE_WATCH_DAILY_USER_CAP`, `PRICE_WATCH_RATE_LIMIT_PER_MIN`
- **Meta WhatsApp Cloud API & Webhook:** `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_NUMBER`, `WHATSAPP_LINK_CODE_EXPIRY_MINUTES`, `WHATSAPP_API_VERSION`, `WHATSAPP_TIMEOUT_SECONDS`, `WHATSAPP_TEMPLATE_LANG`, `WHATSAPP_OTP_TEMPLATE_LANG`, `WHATSAPP_TEMPLATE_OTP`, `WHATSAPP_TEMPLATE_DAILY_SUMMARY`, `WHATSAPP_TEMPLATE_BUDGET_ALERT`, `WHATSAPP_TEMPLATE_RECURRING_REMINDER`, `WHATSAPP_OTP_EXPIRY_MINUTES`, `WHATSAPP_OTP_MAX_ATTEMPTS`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_CHAT_RATE_LIMIT_PER_MIN`, `WHATSAPP_CHAT_MAX_MESSAGE_LEN`, `WHATSAPP_CHAT_MAX_REPLY_LEN`
- **Password Reset Email (Brevo HTTPS API / SMTP):** `BREVO_API_KEY`, `BREVO_SENDER_EMAIL`, `BREVO_SENDER_NAME`, `BREVO_TIMEOUT_SECONDS`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_USE_TLS`, `SMTP_USE_SSL`, `SMTP_TIMEOUT_SECONDS`, `PASSWORD_RESET_TOKEN_EXPIRY_MINUTES`

---

## Deployment on Render with Neon (PostgreSQL)

SmartSpend uses **PostgreSQL** automatically when `DATABASE_URL` is set (`app/schema_postgres.sql` + `psycopg[binary]`) and falls back to **SQLite** locally when `DATABASE_URL` is unset.

1. **Create a Neon PostgreSQL database** and copy its connection string (`postgresql://...`).
2. **Create a Render Web Service** connected to this repository:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn "run:app" --bind 0.0.0.0:$PORT --workers 1`
3. **Add Environment Variables in Render** (names only; enter your own values in the Render dashboard):
   - Core: `FLASK_ENV`, `FLASK_DEBUG`, `SECRET_KEY`, `DATABASE_URL`, `SESSION_COOKIE_SECURE`, `APP_BASE_URL`
   - Password reset email (use **Brevo HTTPS API**, because Render's free plan blocks outbound SMTP): `BREVO_API_KEY`, `BREVO_SENDER_EMAIL`, `BREVO_SENDER_NAME`
   - Optional integrations: `GEMINI_API_KEY`, `GEMINI_MODEL`, `SERPAPI_API_KEY`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_API_VERSION`, `WHATSAPP_TEMPLATE_LANG`, `WHATSAPP_OTP_TEMPLATE_LANG`
4. **Database initialization:** All tables, constraints, indexes, and default categories are created idempotently on first boot by `init_db()`.
5. **Meta WhatsApp Webhook setup (optional):** In Meta App Dashboard → WhatsApp → Configuration → Webhook, set the Callback URL to `https://<your-render-domain>/webhooks/whatsapp`, enter your `WHATSAPP_VERIFY_TOKEN`, click **Verify and save**, and subscribe to the `messages` field.

---

## Known Limitations

- **WhatsApp alerts pending Meta approval:** WhatsApp template messages (`smartspend_verification_otp`, `smartspend_daily_summary`, `smartspend_budget_alert`, `smartspend_recurring_reminder`) are **waiting for Meta template approval** and currently work **only with allowed test numbers** added in the Meta developer dashboard.
- **Free Render sleep delays:** Render's free web service **sleeps when idle**, so first requests experience cold-start latency and scheduled reminders (such as daily summaries or recurring checks triggered externally) may be delayed.
- **Optional external credentials:** Gemini AI, SerpApi, Meta WhatsApp Cloud API, and Brevo/SMTP email require your own credentials. When unconfigured, SmartSpend clearly shows **`Not connected`** (or transparent rule-based fallback for the AI assistant) and never simulates delivery or invents prices/ratings.
- **Public shopping API limits & Voice Search:** OpenStreetMap Overpass mirrors can be slow or temporarily unavailable (handled with retry-once, mirror fallback, caching, and a **Search on Google Maps** link when empty). OSM does not provide live product prices or ratings. SerpApi's free tier is capped at 250 searches/month, and online prices are labeled **`SerpApi Listing`** rather than merchant-verified prices. Web Speech API voice search is unsupported in some browsers (e.g., Firefox) and Marathi/Hindi queries are not auto-translated to English OSM tags.
- **Price Watch scheduling:** Daily automated price checks require an external cron job calling `POST /api/cron/price-watches` with `PRICE_WATCH_CRON_SECRET`, and depend on an active `SERPAPI_API_KEY`.
- **UPI screenshot OCR accuracy:** Tesseract.js downloads language data from jsDelivr CDN on first scan (~10–15 MB, requires internet) and accuracy varies with UPI app layout, dark themes, fonts, or blurry screenshots — always verify extracted values before confirming.
- **PWA offline mode:** For security, the service worker caches only public static assets and shows an offline page when disconnected — there is no offline transaction viewing, editing, or background sync. iOS Safari does not fire `beforeinstallprompt` and requires manual "Add to Home Screen".
- **Postgres live migrations:** Unit tests run against isolated SQLite and SQL-translation checks (`TEST_DATABASE_URL` is unset), so live PostgreSQL verification of migrations v8/v9 should be run against a staging Postgres database (`TEST_DATABASE_URL`) before relying on production deploy.
- **Single-process caches & rate limiters:** TTL caches and rate limiters are stored in memory, matching `--workers 1` on Render's free tier. Horizontal scaling would require a shared store such as Redis.
