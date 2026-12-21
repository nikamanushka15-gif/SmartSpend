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
│   │   └── notifications.py     # In-app notification center queries & read/clear ops
│   ├── routes/
│   │   ├── __init__.py
│   │   ├── auth.py              # Register, login, logout, forgot-password status
│   │   ├── dashboard.py         # Dashboard page, budgets widget & /api/dashboard/charts
│   │   ├── transactions.py      # Transactions, Income, Expenses & custom categories CRUD
│   │   ├── budgets.py           # Monthly overall & category-wise budgets CRUD + API
│   │   ├── notifications.py     # Notification center (filter, mark read, clear)
│   │   ├── settings.py          # Profile, password change, currency, date format, theme
│   │   └── pages.py             # Honest roadmap pages for remaining upcoming modules
│   ├── static/
│   │   ├── css/style.css        # Fintech SaaS design system (Dark Navy, Midnight, Light themes)
│   │   └── js/
│   │       ├── app.js           # Sidebar drawer, modals, alerts, password & theme toggles
│   │       ├── transactions.js  # Add/edit/delete transaction & color picker UX
│   │       ├── budgets.js       # Add/edit/delete budget modal UX
│   │       └── dashboard.js     # Chart.js visualizations from /api/dashboard/charts
│   └── templates/
│       ├── base.html
│       ├── auth/
│       ├── budgets/
│       ├── components/
│       ├── dashboard/
│       ├── notifications/
│       ├── pages/
│       ├── settings/
│       ├── transactions/
│       └── errors/
├── tests/
│   ├── conftest.py
│   ├── test_auth.py
│   ├── test_transactions.py
│   ├── test_dashboard.py
│   └── test_phase2a.py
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
- Automated pytest suite (`23` tests) covering auth, CSRF, validation, CRUD, categories, filtering, sidebar markup, dashboard math, and cross-user isolation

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

### ⏳ Not Yet Implemented (Planned Phases)
- **Phase 2B:** Full Analytics page & Savings Goals (targets, contributions, visual progress)
- **Phase 3:** Recurring Expenses (schedules + duplicate-safe occurrence tracking), Split Expenses (groups, equal/custom shares, settlements), Financial Calendar (month/week/day views), PDF (ReportLab) & Excel (OpenPyXL) report exports
- **Phase 4 (External Integrations — require API keys):** Smart Shopping Assistant (Google Maps Platform & merchant/product APIs), AI Financial Assistant (LLM API + transparent rule-based fallback), WhatsApp Notifications (Twilio or WhatsApp Business Platform), SMTP password reset emails

---

## Security Notes
- Passwords are never stored in plain text (hashed with Werkzeug).
- Every state-changing request (`POST`/`PUT`/`PATCH`/`DELETE`) is protected with a per-session CSRF token checked via `hmac.compare_digest`.
- Every database query scopes user records by `g.user["id"]`, preventing cross-user access.
- Category ownership is validated on the server before inserting or updating any transaction.
- Secrets and database files are excluded via `.gitignore`.
