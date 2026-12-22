# SmartSpend

**Spend smart. Save better.**

SmartSpend is a full-stack personal finance and smart shopping assistant built with **Python (Flask)**, **SQLite**, **HTML5/CSS3/JavaScript**, **Chart.js**, and **Lucide Icons**.

This project is being built cleanly in phases so every feature is genuinely connected to the backend and database — with zero hardcoded financial figures and zero fake external API results.

---

## Project Structure

```text
SmartSpent/
├── app/
│   ├── __init__.py              # Application factory, security headers, CSRF & filters
│   ├── config.py                # Environment-based Flask configuration
│   ├── constants.py             # Default categories, sources, currencies, nav & roadmap metadata
│   ├── db.py                    # SQLite connection, foreign keys, versioned migrations & seeding
│   ├── schema.sql               # Relational schema (core + Phase 2A tables, indexes & constraints)
│   ├── security.py              # CSRF tokens, login_required, input validation helpers
│   ├── services/
│   │   ├── __init__.py
│   │   ├── finance.py           # User-scoped calculations, queries, charts & insights
│   │   ├── budgets.py           # Budget progress math & deduplicated threshold alerts
│   │   ├── savings.py           # Savings goals & contributions progress calculations
│   │   ├── analytics.py         # Date-range aggregations, weekly buckets & month comparison
│   │   ├── recurring.py         # Month-end safe recurrence & duplicate-proof generation
│   │   ├── splits.py            # Exact paise splits, balances & greedy settlements
│   │   ├── calendar.py          # Month/week/day calendar & recurring projections
│   │   ├── reports.py           # ReportLab Unicode PDF & formula-safe OpenPyXL Excel
│   │   ├── assistant.py         # Gemini AI backend, anonymous context, fallback & rate limit
│   │   ├── shopping.py          # OSM Overpass (retry/mirrors) + SerpApi India, TTL cache & limits
│   │   ├── whatsapp.py          # Meta WhatsApp Cloud API OTP, templates, webhook & STOP opt-out
│   │   ├── email_service.py     # SMTP password reset email & SHA-256 one-time expiring tokens
│   │   └── notifications.py     # In-app notification center queries & read/clear ops
│   ├── routes/
│   │   ├── __init__.py
│   │   ├── auth.py              # Register, login, logout, SMTP forgot/reset password
│   │   ├── dashboard.py         # Dashboard page, budgets/goals widgets & /api/dashboard/charts
│   │   ├── transactions.py      # Transactions, Income, Expenses & custom categories CRUD
│   │   ├── budgets.py           # Monthly overall & category-wise budgets CRUD + API
│   │   ├── savings.py           # Savings goals & contributions CRUD + API
│   │   ├── analytics.py         # Analytics page & /api/analytics/data endpoint
│   │   ├── recurring.py         # Recurring schedules CRUD, pause/resume/cancel & processor
│   │   ├── splits.py            # Expense groups, members, splits, balances & settlements
│   │   ├── calendar.py          # Month/week/day financial calendar views
│   │   ├── reports.py           # Report preview, PDF & Excel downloads
│   │   ├── assistant.py         # AI Assistant chat page & /api/assistant/ask endpoint
│   │   ├── shopping.py          # Smart Shopping page & /api/shopping/* endpoints
│   │   ├── notifications.py     # Notification center (IST timestamps, live WhatsApp status)
│   │   ├── settings.py          # Profile, password, currency, date format, theme & WhatsApp
│   │   ├── webhooks.py          # Meta WhatsApp GET handshake & HMAC-verified POST receiver
│   │   └── pages.py             # Placeholder blueprint (all 15 sidebar items live!)
│   ├── static/
│   │   ├── css/style.css        # Fintech SaaS design system (Dark Navy, Midnight, Light themes)
│   │   └── js/
│   │       ├── app.js           # Sidebar toggle, modals, alerts, password & theme toggles
│   │       ├── transactions.js  # Add/edit/delete transaction & color picker UX
│   │       ├── budgets.js       # Add/edit/delete budget modal UX
│   │       ├── savings.js       # Savings goal & contribution modal UX
│   │       ├── analytics.js     # Chart.js analytics visualizations from /api/analytics/data
│   │       ├── recurring.js     # Recurring schedule modal UX
│   │       ├── splits.js        # Equal/custom split preview & quick-settle modal UX
│   │       ├── assistant.js     # XSS-safe AI Assistant chat client
│   │       ├── shopping.js      # Leaflet map + XSS-safe Overpass & SerpApi client
│   │       └── dashboard.js     # Chart.js visualizations from /api/dashboard/charts
│   └── templates/
│       ├── analytics/
│       ├── assistant/
│       ├── base.html
│       ├── auth/
│       ├── budgets/
│       ├── calendar/
│       ├── components/
│       ├── dashboard/
│       ├── notifications/
│       ├── pages/
│       ├── recurring/
│       ├── reports/
│       ├── savings/
│       ├── settings/
│       ├── shopping/
│       ├── splits/
│       ├── transactions/
│       └── errors/
├── tests/
│   ├── conftest.py
│   ├── test_auth.py
│   ├── test_transactions.py
│   ├── test_dashboard.py
│   ├── test_phase2a.py
│   ├── test_phase2b.py
│   ├── test_phase3a.py
│   ├── test_phase3b.py
│   ├── test_phase4a.py
│   ├── test_phase4b.py
│   ├── test_phase4c.py
│   └── test_phase4d.py
├── instance/                    # Gitignored runtime SQLite DB (created automatically)
├── .env.example                 # Safe template of environment variables
├── .gitignore
├── requirements.txt
└── run.py                       # Entry point
```

---

## How to Run Locally

1. **Activate the virtual environment** (PowerShell):
   ```powershell
   .venv\Scripts\Activate.ps1
   ```
   *(If creating from scratch: `python -m venv .venv`)*

2. **Install dependencies**:
   ```powershell
   pip install -r requirements.txt
   ```

3. **Create your `.env` file** (optional for local dev, recommended):
   ```powershell
   Copy-Item .env.example .env
   ```
   Update `SECRET_KEY` in `.env` with a strong random string.

4. **Start the application**:
   ```powershell
   python run.py
   ```
   Open `http://127.0.0.1:5000` in your browser. The SQLite database (`instance/smartspend.db`) and default categories are initialized automatically on startup.

   You can also re-run schema initialization or migrations anytime using:
   ```powershell
   flask --app run init-db
   flask --app run migrate-db
   flask --app run send-daily-summaries   # Dispatch opted-in WhatsApp daily summaries
   ```

5. **Run automated tests**:
   ```powershell
   pytest -v
   ```

---

## Implementation Status

### ✅ Completed — Phase 1 (Core Foundation)
- Modular Flask application factory & environment configuration
- SQLite relational schema (`users`, `user_settings`, `categories`, `transactions`) with foreign keys, unique case-insensitive indexes, and timestamps
- Responsive SaaS dashboard shell with all 15 sidebar items, desktop collapse/expand + mobile slide-over drawer (with `localStorage` state), automatic CSS/JS cache-busting (`?v=`), and INR default currency formatting
- Authentication: Register, Login, Logout, password visibility toggle, Werkzeug password hashing, session security, CSRF protection, and honest Forgot Password status page
- Strict per-user data isolation enforced on every query and API endpoint
- Live Dashboard calculated from SQLite:
  - Total Balance, Total Income, Total Expenses, Monthly Savings & Savings Rate
  - Income vs Expenses bar chart (Chart.js, last 6 months)
  - Expense Category Breakdown doughnut chart with Month / All toggle
  - Monthly Spending & Net Savings trend line chart
  - Recent Transactions with inline Edit/Delete
  - Smart Insights clearly distinguishing **Calculated Fact** vs **Suggestion**
  - Quick Add Transaction modal & helpful empty states
- Full Income Management (Add, Edit, Delete, Search, Date/Source filter, Sort)
- Full Expense Management (Add, Edit, Delete, Search, Category/Payment/Date filter, Sort)
- Custom Expense Category creation & safe deletion (preserves snapshot labels on historical transactions)
- Unified Transactions page with live filtered summary strip and dedicated Search & Filter panels (with Payment Method filter & Title A–Z sort across all three pages)
- Automated pytest suite (`67` tests) covering auth, CSRF, validation, CRUD, categories, filtering, sidebar markup, dashboard math, migrations, mocked APIs, webhooks, IST display, and cross-user isolation

### ✅ Completed — Phase 2A (Budgets, Notifications & Settings)
- Safe versioned SQLite migration system (`schema_migrations` table + `flask migrate-db` CLI) preserving existing Phase 1 data
- New relational tables with foreign keys, unique constraints, and indexes: `budgets` and `notifications`
- **Budgets** (overall monthly & category-wise):
  - Create, edit, delete, month navigation & jump-to-month
  - Real `spent`, `remaining`, `percentage`, and status (`On Track`, `80%+ Used`, `Exceeded`) calculated directly from expense records using `Decimal` arithmetic
  - Duplicate scope protection (at most one overall budget and one budget per category per user per month)
  - Connected directly to the Dashboard's **Budget Progress** card and Smart Insights
- **In-app Notification Center**:
  - Read/unread status, filter (`All`, `Unread`, `Read`), mark single read, mark all read, delete single, clear read, clear all
  - Topbar bell & sidebar unread count badges
  - Exact threshold alerts automatically triggered at **>= 80% usage** and **> 100% exceeded**, deduplicated via partial `UNIQUE (user_id, dedup_key)` index so duplicates are never created for the same budget, period, and threshold
- **Settings**:
  - Edit profile (full name & unique email validation)
  - Change password (requires current password, enforces strength rules & confirmation)
  - Currency (`INR` default, `USD`, `EUR`, `GBP`) live across the entire app
  - Date format (`YYYY-MM-DD`, `DD/MM/YYYY`, `MM/DD/YYYY`, `DD MMM YYYY`) live via `fmt_date` Jinja filter
  - Theme preference (`Dark Navy`, `Midnight Slate`, `Light Studio`) applied dynamically via `data-theme`
- Automated Phase 2A pytest suite covering CRUD, exact 79.99%/80%/100%/105%/125% thresholds, deduplication, notification actions, settings flows, cross-user isolation, and legacy Phase 1 → Phase 2A migration safety

### ✅ Completed — Phase 2B (Savings Goals & Analytics)
- Safe versioned migration `3` (`phase2b_savings_goals`) adding `savings_goals` and `savings_contributions` with foreign keys (`ON DELETE CASCADE`) and indexes while preserving all existing Phase 1 & Phase 2A data
- **Savings Goals** (`/savings`):
  - Create, edit, and delete named goals with target amount, optional target date, and notes
  - Add and remove individual contributions stored in `savings_contributions`
  - Exact `Decimal`-based `saved`, `remaining`, `percentage`, `Goal Reached` status, visual progress bar, and collapsible contribution history
  - Connected directly to the Dashboard's **Savings Progress** card
- **Analytics** (`/analytics` & `/api/analytics/data`):
  - Powered strictly by the logged-in user's SQLite transactions (with honest empty states when no data exists)
  - Custom date-range filter (`From Date`, `To Date`) plus quick presets (`Last 30 Days`, `This Month`, `3 Months`, `6 Months`, `This Year`, `All Time`)
  - Period KPI cards including **Highest Spending Category**
  - **Previous Month Comparison** (current vs previous calendar month for income, expenses, and net savings)
  - Real Chart.js visualizations: **Monthly Income**, **Monthly Expenses**, **Income vs Expenses & Net Savings**, **Category-wise Expenses Pie Chart**, and **Weekly Spending** (Monday-start week buckets)
  - Theme-aware chart styling across Dark Navy, Midnight Slate, and Light Studio themes
- Automated Phase 2B tests covering goals CRUD, contributions, exact progress math, dashboard integration, date-range analytics, swapped dates, previous month comparison, cross-user isolation, and Phase 2A → 2B migration safety

### ✅ Completed — Phase 3A (Recurring Expenses & Split Expenses)
- Safe versioned migration `4` (`phase3a_recurring_and_splits`) adding `recurring_expenses`, `recurring_occurrences`, `expense_groups`, `group_members`, `split_expenses`, `expense_shares`, and `settlements` while preserving all existing data
- **Recurring Expenses** (`/recurring`):
  - Daily, weekly, monthly (anchor-day preserved across Feb/30-day months), and yearly (leap-day safe) schedules
  - Create, edit, pause, resume, cancel, delete schedule (keeps past generated transactions)
  - Hard duplicate prevention via `UNIQUE(recurring_id, due_date)` in `recurring_occurrences` — reserves the occurrence row before inserting into `transactions`
  - Deduplicated upcoming payment reminders sent to the Notification Center & automatic budget threshold sync on generated expenses
  - Expandable processed occurrence history per schedule
- **Split Expenses** (`/splits` & `/splits/groups/<id>`):
  - Expense groups, participants (duplicate guard & safe delete blocking when referenced), and safe FK-ordered group deletion
  - Equal split (integer paise remainder distribution so shares sum exactly to total) and custom share split (strict exact-total validation with live sum preview)
  - Per-member net balances, greedy **Who Owes Whom** transfer suggestions, and settlements with Pending ↔ Settled toggle
- Automated Phase 3A tests covering month-end/leap-year math, rewind-retry duplicate prevention, pause/cancel guards, reminders, exact splits, custom share mismatch rejection, pending vs settled balances, cross-user isolation, and Phase 2B → 3A migration safety

### ✅ Completed — Phase 3B (Financial Calendar & Reports)
- **Financial Calendar** (`/calendar`):
  - **Month**, **Week**, and **Day** views powered by real SQLite transactions
  - Daily income/expense indicators, totals, period summary (excluding padding days from adjacent months), navigation (`prev`/`next`/`Today`/jump-to-date)
  - Upcoming active recurring payments projected cleanly without creating DB duplicates
  - Selected date detail panel with **Edit/Delete** and **Quick Add Income/Expense** pre-filled with that date
- **Reports** (`/reports`, `/reports/export/pdf`, `/reports/export/excel`):
  - Monthly or custom date-range preview and downloads (generated in memory via `BytesIO` — no stray temp files)
  - **PDF (ReportLab):** Embeds a verified Unicode TTF font (`SmartSpendSans` / `Segoe UI` fallback chain) containing the `₹` (`U+20B9`) glyph so the Rupee symbol renders crisply alongside user details, totals, savings, category breakdown, budget summary, and transactions
  - **Excel (OpenPyXL):** Multi-sheet workbook (`Summary`, `Transactions`, `Categories`, `Budgets`) with **formula injection prevention** (`sanitize_excel_text` prefixes leading `=`, `+`, `-`, `@`, `\t`, `\r` — including after whitespace — with `'`)
- Automated Phase 3B tests covering month/week/day calendar views, recurring projection, `U+20B9` TTF font verification, PDF embedding, Excel sheet totals, formula injection sanitization, and cross-user isolation

### ✅ Completed — Phase 4A (AI Financial Assistant)
- Official **`google-genai`** Python SDK integration from the Flask backend only (`GEMINI_API_KEY`, `GEMINI_MODEL` default `gemini-3.5-flash-lite`, never exposed to frontend)
- All financial figures are calculated strictly in Python (`build_safe_financial_context`) and sent as an **anonymous numeric summary** — never email, password hash, full name, transaction notes, or other users' data
- **Transparent rule-based fallback** when `GEMINI_API_KEY` is missing or the Gemini API fails/times out — clearly badged (`Gemini AI (<model>)` vs `Rule-Based Fallback` with honest reason) and never pretending fallback is Gemini
- **Security & limits:** CSRF-protected `POST /api/assistant/ask`, `2–500` character input validation, per-user sliding-window rate limiter (`ASSISTANT_RATE_LIMIT_PER_MIN`, default `10/min`, HTTP `429` + `Retry-After`), 15s upstream timeout, and XSS-safe `textContent` chat rendering
- Automated Phase 4A tests with mocked Gemini client verifying prompt PII/isolation safety, fallback on missing key & API failure, rate limiting, input bounds, CSRF, and key non-exposure

### ✅ Completed — Phase 4B (Smart Shopping)
- **Nearby Physical Stores (OpenStreetMap — Leaflet + Overpass API):**
  - Explicit permission-based browser geolocation (`Use My Location`) plus manual latitude/longitude fallback and radius picker (`1–5 km`)
  - Backend-only Overpass API calls with custom SmartSpend `User-Agent`, configurable mirror list (`OVERPASS_API_URLS` with retry-once and automatic backup mirror fallback across `overpass-api.de`, `maps.mail.ru`, and `overpass.private.coffee`), timeout (`OVERPASS_TIMEOUT_SECONDS`, default `8s`), `2 km` default radius, `20`-result cap, safe regex-escaped query builder, HTTP 200 non-JSON/HTML error detection, coordinate-free backend error logging, inline **Retry** button on failures, `15`-minute TTL cache (rounded coords), and per-user rate limit
  - Interactive **Leaflet** map with visible **`© OpenStreetMap contributors` (ODbL)** attribution, store cards showing name, address, exact Haversine distance, opening hours (when available), **`Rating unavailable`**, **`Price unavailable`**, and OSM Directions link
- **Online Comparison (SerpApi Google Shopping India):**
  - Backend-only `SERPAPI_API_KEY` (`engine=google_shopping`, `gl=in`, `hl=en`) — never exposed to frontend
  - Shows honest **`Not connected`** status when `SERPAPI_API_KEY` is missing (zero fake prices)
  - Displays product name, image, price (**`Price unavailable`** if missing), seller, rating (**`Rating unavailable`** if missing), delivery info, and safe `http/https`-validated product link
  - Sorting: Lowest price, Highest rating, Seller (A–Z) — unavailable items always sorted last
  - `30`-minute TTL cache (`SHOPPING_CACHE_TTL_SECONDS`) and per-user rate limit (`SHOPPING_RATE_LIMIT_PER_MIN`, default `6/min`) to protect the 250/month free-tier quota
- **Smart Recommendations:** Nearest physical store, lowest verified online price, highest-rated online option, and transparent best-value score (`60%` price + `40%` rating across online items with both fields)
- All **15 sidebar sections** are now live, backend-connected pages!

### ✅ Completed — Phase 4C (Meta WhatsApp Cloud API & SMTP Password Reset)
- Safe versioned migration `5` (`phase4c_whatsapp_and_password_reset`) adding `whatsapp_preferences`, `whatsapp_delivery_log`, and `password_reset_tokens` with foreign keys, `UNIQUE` dedup/token indexes, and full preservation of existing data
- **Meta WhatsApp Cloud API (NOT Twilio):**
  - Uses official Graph API endpoint `POST https://graph.facebook.com/{WHATSAPP_API_VERSION}/{WHATSAPP_PHONE_NUMBER_ID}/messages` (default `v27.0`), reading `WHATSAPP_ACCESS_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID` from `.env` (never exposed to frontend)
  - Shows honest **`Not connected`** status in Settings when credentials are missing — never fakes OTP verification or message delivery
  - **Settings page (`/settings#whatsapp-section`):** link phone number (E.164 normalization), 6-digit hashed OTP verification (expiry + attempt cap), explicit opt-in checkbox (blocked until verified), per-notification toggles (`daily_summary`, `budget_80`, `budget_exceeded`, `recurring_reminder`), manual **Send Today's Summary Now** button, **Disconnect WhatsApp**, and recent delivery status log with masked phone numbers
  - **Notifications page (`/notifications`):** replaces legacy placeholder text with live user-scoped Meta Cloud API status (`Not connected` / `Not linked` / `Active` / `Opted out`), webhook status, IST (`Asia/Kolkata`) timestamps (while keeping UTC in SQLite), and a direct link to `/settings#whatsapp-section`
  - **Approved template alerts:** wired automatically into `sync_budget_notifications` (`80%` warning & exceeded), `process_due_recurring` (upcoming reminder), and `flask send-daily-summaries` CLI command (daily summary)
  - Atomic deduplication via `UNIQUE(user_id, dedup_key)` in `whatsapp_delivery_log`; never sends without verified number + explicit opt-in + enabled toggle; records `sent`/`failed` delivery status and handles API/network failures gracefully
- **SMTP Password Reset Email (`/forgot-password` & `/reset-password/<token>`):**
  - Uses `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_USE_TLS`, `SMTP_USE_SSL`, and `PASSWORD_RESET_TOKEN_EXPIRY_MINUTES` from `.env`
  - Shows honest **`Not connected`** status when SMTP settings are missing
  - High-entropy `secrets.token_urlsafe(32)` tokens stored solely as SHA-256 hashes, single-use (consumed atomically), expiring, and invalidated whenever a newer link is requested
  - Generic non-enumerating response on `/forgot-password`
- Automated Phase 4C tests with mocked Meta Cloud API and mocked SMTP covering missing credentials, OTP hashing/expiry/wrong attempts, opt-in gate, dedup, failure handling, cross-user isolation, one-time token reuse/expiry, and v4 → v5 migration safety

### ✅ Completed — Phase 4D (WhatsApp Cloud API Webhook & Chat Assistant)
- Safe versioned migration `6` (`phase4d_whatsapp_chat_webhook`) adding `whatsapp_processed_messages` (unique `message_id` dedup) and safely rebuilding `whatsapp_delivery_log` to allow `'chat_reply'` and nullable `user_id` for unlinked prompts
- **Webhook endpoint (`/webhooks/whatsapp`):**
  - `GET`: Meta verification handshake (`hub.mode=subscribe`, constant-time `hub.verify_token` check against `WHATSAPP_VERIFY_TOKEN`, returns raw `hub.challenge`)
  - `POST`: verifies `X-Hub-Signature-256` HMAC-SHA256 against the raw request body using `WHATSAPP_APP_SECRET` (exempt from browser CSRF; invalid or missing signatures rejected with HTTP `403`)
  - Deduplicates repeated Meta `wamid.*` deliveries, rate-limits per sender phone number (`WHATSAPP_CHAT_RATE_LIMIT_PER_MIN`), and caps message length (`WHATSAPP_CHAT_MAX_MESSAGE_LEN`)
- **Privacy & Assistant Reuse:**
  - Matches sender strictly to a user who is **linked, verified, AND opted in** — unlinked numbers receive a short prompt to link in Settings with zero financial data leaked
  - Reuses `ask_assistant` (Python-computed figures, Gemini when configured, rule-based fallback otherwise), strips markdown into short plain-text replies, and supports **`STOP`** to immediately turn off WhatsApp alerts and chat access
  - Sends plain-text replies via Meta Cloud API (`type: "text"`), logs delivery status, handles failures gracefully, and shows honest **`Not connected`** when credentials are missing
- Automated Phase 4D tests covering handshake, signature rejection, unlinked privacy, linked queries, duplicate message suppression, `STOP` opt-out, rate limiting, missing credentials, and v5 → v6 migration safety

#### Setting Up the Meta WhatsApp Webhook
1. Add these values to your local `.env`:
   - `WHATSAPP_ACCESS_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID` (from Meta App Dashboard → WhatsApp → API Setup)
   - `WHATSAPP_VERIFY_TOKEN` (any strong random secret string you choose)
   - `WHATSAPP_APP_SECRET` (from Meta App Dashboard → App Settings → Basic → App Secret)
2. Expose your local Flask server over HTTPS during testing (e.g. `ngrok http 5000` or your deployed HTTPS domain).
3. In **Meta App Dashboard → WhatsApp → Configuration → Webhook**:
   - **Callback URL:** `https://<your-domain>/webhooks/whatsapp`
   - **Verify token:** the exact `WHATSAPP_VERIFY_TOKEN` from `.env`
   - Click **Verify and save** (triggers `GET /webhooks/whatsapp`).
4. Under **Webhook fields**, subscribe to **`messages`**.
5. Link, verify, and opt in to your phone number in SmartSpend **Settings**, then send a WhatsApp question such as `How much did I spend this month?` or `STOP` to opt out.

### Deploying on Render (Free Plan)
SmartSpend supports PostgreSQL via `DATABASE_URL` in production while keeping SQLite locally when `DATABASE_URL` is unset. Password reset emails automatically use **Brevo's HTTPS API** when `BREVO_API_KEY` is set (since Render's free tier blocks outbound SMTP).

- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `gunicorn "run:app" --bind 0.0.0.0:$PORT --workers 1`
- **Database tables:** Created and seeded automatically and idempotently on startup (`init_db()` using `app/schema_postgres.sql`).
- **Required Env Vars:** `FLASK_ENV=production`, `FLASK_DEBUG=0`, `SECRET_KEY`, `DATABASE_URL`, `SESSION_COOKIE_SECURE=1`
- **Optional Env Vars:** `BREVO_API_KEY`, `BREVO_SENDER_EMAIL`, `BREVO_SENDER_NAME`, `APP_BASE_URL`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `SERPAPI_API_KEY`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_OTP_TEMPLATE_LANG`

### Known Limitations
- **WhatsApp templates are pending Meta approval:** Live delivery of verification OTPs (`smartspend_verification_otp`), daily summaries (`smartspend_daily_summary`), budget alerts (`smartspend_budget_alert`), and recurring reminders (`smartspend_recurring_reminder`) requires those templates to be approved in Meta WhatsApp Manager along with valid `WHATSAPP_ACCESS_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID` values in `.env`.
- **Optional external credentials:** Gemini AI (`GEMINI_API_KEY`), SerpApi Google Shopping India (`SERPAPI_API_KEY`), Meta WhatsApp Cloud API (`WHATSAPP_*`), and SMTP password reset (`SMTP_*`) require your own credentials. When unconfigured, SmartSpend clearly shows **`Not connected`** (or transparent rule-based calculations for the AI assistant) and never simulates delivery or invents prices/ratings.
- **OpenStreetMap Overpass & SerpApi limits:** Public Overpass mirrors can be busy or temporarily unavailable (handled with retry-once, backup mirrors, caching, and a **Search on Google Maps** link when no shops are found). OpenStreetMap does not provide live product prices or ratings. SerpApi's free plan is limited to 250 searches/month. Online product prices show **`SerpApi Listing`** rather than merchant-side verification.
- **Local/single-process architecture:** SQLite (`instance/smartspend.db`) and in-memory TTL caches/rate limiters are suited for local and single-process deployments. For production hosting, run behind HTTPS with a production WSGI server (e.g., Gunicorn/Waitress), set `SESSION_COOKIE_SECURE=1` and a strong `SECRET_KEY`, and move caches/rate limiters to shared storage if scaling horizontally.
- **Development server:** `python run.py` uses Flask's built-in development server and is not intended for production use.

### ⏳ Optional External Credentials Needed (For Live Delivery)
- Populate `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, and `WHATSAPP_APP_SECRET` (and wait for Meta template approval) for live WhatsApp alerts & chat assistant
- Populate `SMTP_*` variables for live password reset emails
- Populate `GEMINI_API_KEY` (Phase 4A) and `SERPAPI_API_KEY` (Phase 4B) if not yet added

---

## Security Notes
- Passwords are never stored in plain text (hashed with Werkzeug).
- Every state-changing request (`POST`/`PUT`/`PATCH`/`DELETE`) is protected with a per-session CSRF token checked via `hmac.compare_digest`.
- Every database query scopes user records by `g.user["id"]`, preventing cross-user access.
- Category ownership is validated on the server before inserting or updating any transaction.
- Secrets and database files are excluded via `.gitignore`.
