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
│   ├── db.py                    # SQLite connection, foreign key enforcement & seeding
│   ├── schema.sql               # Relational database schema with indexes & constraints
│   ├── security.py              # CSRF tokens, login_required, input validation helpers
│   ├── services/
│   │   ├── __init__.py
│   │   └── finance.py           # User-scoped calculations, queries, charts & insights
│   ├── routes/
│   │   ├── __init__.py
│   │   ├── auth.py              # Register, login, logout, forgot-password status
│   │   ├── dashboard.py         # Dashboard page & /api/dashboard/charts endpoint
│   │   ├── transactions.py      # Transactions, Income, Expenses & custom categories CRUD
│   │   └── pages.py             # Honest Phase 2–4 roadmap pages for remaining sidebar links
│   ├── static/
│   │   ├── css/style.css        # Modern dark-navy fintech SaaS design system
│   │   └── js/
│   │       ├── app.js           # Sidebar drawer, modals, alerts, password visibility toggle
│   │       ├── transactions.js  # Add/edit/delete transaction & color picker UX
│   │       └── dashboard.js     # Chart.js visualizations from /api/dashboard/charts
│   └── templates/
│       ├── base.html
│       ├── auth/
│       ├── components/
│       ├── dashboard/
│       ├── transactions/
│       ├── pages/
│       └── errors/
├── tests/
│   ├── conftest.py
│   ├── test_auth.py
│   ├── test_transactions.py
│   └── test_dashboard.py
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

   You can also re-run schema initialization anytime using:
   ```powershell
   flask --app run init-db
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
- Modern dark-navy responsive SaaS dashboard shell with all 15 sidebar items, mobile drawer, and INR default currency formatting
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
- Unified Transactions page with live filtered summary strip
- Automated pytest suite covering auth, CSRF, validation, CRUD, categories, filtering, dashboard math, and cross-user isolation

### ⏳ Not Yet Implemented (Planned Phases)
- **Phase 2:** Budgets (monthly & category-wise with 80% / exceeded alerts), full Analytics page, Savings Goals & contributions, In-app Notification Center, Settings (profile update, change password, currency/date preferences)
- **Phase 3:** Recurring Expenses (schedules + duplicate-safe occurrence tracking), Split Expenses (groups, equal/custom shares, settlements), Financial Calendar (month/week/day views), PDF (ReportLab) & Excel (OpenPyXL) report exports
- **Phase 4 (External Integrations — require API keys):** Smart Shopping Assistant (Google Maps Platform & merchant/product APIs), AI Financial Assistant (LLM API + transparent rule-based fallback), WhatsApp Notifications (Twilio or WhatsApp Business Platform), SMTP password reset emails

---

## Security Notes
- Passwords are never stored in plain text (hashed with Werkzeug).
- Every state-changing request (`POST`/`PUT`/`PATCH`/`DELETE`) is protected with a per-session CSRF token checked via `hmac.compare_digest`.
- Every database query scopes user records by `g.user["id"]`, preventing cross-user access.
- Category ownership is validated on the server before inserting or updating any transaction.
- Secrets and database files are excluded via `.gitignore`.
