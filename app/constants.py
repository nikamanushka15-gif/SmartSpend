"""Shared constants and default domain data for SmartSpend."""

DEFAULT_EXPENSE_CATEGORIES = [
    ("Food", "#38bdf8"),
    ("Transportation", "#60a5fa"),
    ("Education", "#818cf8"),
    ("Rent", "#2dd4bf"),
    ("Bills", "#f59e0b"),
    ("Healthcare", "#f472b6"),
    ("Shopping", "#a78bfa"),
    ("Entertainment", "#fb7185"),
    ("Travel", "#34d399"),
    ("Personal Care", "#c084fc"),
    ("Subscriptions", "#fbbf24"),
    ("Other", "#94a3b8"),
]

DEFAULT_INCOME_SOURCES = [
    ("Salary", "#34d399"),
    ("Pocket Money", "#38bdf8"),
    ("Freelancing", "#60a5fa"),
    ("Business", "#2dd4bf"),
    ("Investments", "#818cf8"),
    ("Other", "#94a3b8"),
]

PAYMENT_METHODS = [
    "UPI",
    "Cash",
    "Debit Card",
    "Credit Card",
    "Bank Transfer",
    "Net Banking",
    "Wallet",
    "Other",
]

CURRENCY_SYMBOLS = {
    "INR": "₹",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
}

DEFAULT_CURRENCY = "INR"

DATE_FORMATS = [
    ("YYYY-MM-DD", "%Y-%m-%d", "2026-12-20"),
    ("DD/MM/YYYY", "%d/%m/%Y", "20/12/2026"),
    ("MM/DD/YYYY", "%m/%d/%Y", "12/20/2026"),
    ("DD MMM YYYY", "%d %b %Y", "20 Dec 2026"),
]

DATE_FORMAT_STRFTIME = {code: fmt for code, fmt, _ in DATE_FORMATS}

THEMES = [
    ("dark", "Dark Navy (Default)", "Deep navy fintech theme with subtle blue accents"),
    ("midnight", "Midnight Slate", "Ultra-dark charcoal slate with crisp contrast"),
    ("light", "Light Studio", "Clean bright workspace with soft blue highlights"),
]

ALLOWED_THEMES = {code for code, _, _ in THEMES}

# All 15 sidebar navigation items in exact required order
NAV_ITEMS = [
    {"id": "dashboard", "label": "Dashboard", "icon": "layout-dashboard", "endpoint": "dashboard.index", "group": "Core", "phase": 1},
    {"id": "transactions", "label": "Transactions", "icon": "arrow-left-right", "endpoint": "transactions.index", "group": "Core", "phase": 1},
    {"id": "income", "label": "Income", "icon": "trending-up", "endpoint": "transactions.income", "group": "Core", "phase": 1},
    {"id": "expenses", "label": "Expenses", "icon": "trending-down", "endpoint": "transactions.expenses", "group": "Core", "phase": 1},
    {"id": "budgets", "label": "Budgets", "icon": "wallet", "endpoint": "budgets.index", "group": "Planning", "phase": 1},
    {"id": "analytics", "label": "Analytics", "icon": "bar-chart-3", "endpoint": "analytics.index", "group": "Planning", "phase": 1},
    {"id": "savings", "label": "Savings Goals", "icon": "piggy-bank", "endpoint": "savings.index", "group": "Planning", "phase": 1},
    {"id": "recurring", "label": "Recurring Expenses", "icon": "repeat", "endpoint": "recurring.index", "group": "Planning", "phase": 1},
    {"id": "splits", "label": "Split Expenses", "icon": "users", "endpoint": "splits.index", "group": "Planning", "phase": 1},
    {"id": "calendar", "label": "Financial Calendar", "icon": "calendar-days", "endpoint": "calendar.index", "group": "Tools", "phase": 1},
    {"id": "shopping", "label": "Smart Shopping", "icon": "shopping-bag", "endpoint": "pages.shopping", "group": "Smart", "phase": 4},
    {"id": "assistant", "label": "AI Assistant", "icon": "sparkles", "endpoint": "pages.assistant", "group": "Smart", "phase": 4},
    {"id": "reports", "label": "Reports", "icon": "file-text", "endpoint": "reports.index", "group": "Tools", "phase": 1},
    {"id": "notifications", "label": "Notifications", "icon": "bell", "endpoint": "notifications.index", "group": "Account", "phase": 1},
    {"id": "settings", "label": "Settings", "icon": "settings", "endpoint": "settings.index", "group": "Account", "phase": 1},
]

# Metadata for clean, honest Phase 2+ roadmap pages
UPCOMING_PAGES = {
    "budgets": {
        "title": "Budgets",
        "phase": "Phase 2",
        "icon": "wallet",
        "description": "Create monthly and category-wise spending limits with real-time progress tracking and 80% / exceeded warnings.",
        "features": [
            "Monthly overall budget and category-wise budgets",
            "Live spent, remaining, and percentage-used indicators",
            "Automatic warnings at 80% usage and when exceeded",
            "Calculated directly from your logged expenses",
        ],
    },
    "analytics": {
        "title": "Analytics",
        "phase": "Phase 2",
        "icon": "bar-chart-3",
        "description": "Explore deeper monthly, weekly, and custom date-range comparisons across all your income and expense records.",
        "features": [
            "Monthly income and expense trend charts",
            "Weekly spending breakdown and savings analysis",
            "Previous month comparison and top spending category",
            "Custom date-range filtering powered by SQLite",
        ],
    },
    "savings": {
        "title": "Savings Goals",
        "phase": "Phase 2",
        "icon": "piggy-bank",
        "description": "Set target amounts and deadlines for your financial goals and record contributions over time.",
        "features": [
            "Multiple named savings goals with target dates",
            "Add contributions and track remaining amounts",
            "Visual progress indicators backed by database tables",
            "Edit or delete goals at any time",
        ],
    },
    "recurring": {
        "title": "Recurring Expenses",
        "phase": "Phase 3",
        "icon": "repeat",
        "description": "Schedule daily, weekly, monthly, or yearly expenses such as rent, bills, and subscriptions without duplicate entries.",
        "features": [
            "Separate recurring schedule and occurrence tracking tables",
            "Edit, pause, resume, or cancel schedules",
            "Reliable date handling that prevents duplicates",
            "Upcoming payment reminders",
        ],
    },
    "splits": {
        "title": "Split Expenses",
        "phase": "Phase 3",
        "icon": "users",
        "description": "Manage shared expenses with friends, roommates, or classmates with exact balance calculations.",
        "features": [
            "Create groups and add participants",
            "Equal splits and custom share splits with total validation",
            "Track who owes whom accurately",
            "Record settlements and mark balances as settled",
        ],
    },
    "calendar": {
        "title": "Financial Calendar",
        "phase": "Phase 3",
        "icon": "calendar-days",
        "description": "Visualize income, expenses, daily totals, and upcoming recurring payments across monthly, weekly, and daily views.",
        "features": [
            "Color-coded income and expense indicators on each date",
            "Daily totals and date-wise transaction details",
            "Month navigation and quick-add for a selected date",
            "Upcoming recurring payment markers",
        ],
    },
    "shopping": {
        "title": "Smart Shopping",
        "phase": "Phase 4",
        "icon": "shopping-bag",
        "description": "Compare nearby physical stores and online platforms using real provider integrations — never simulated prices.",
        "features": [
            "Nearby physical store search via Google Maps Platform (requires API key)",
            "Online product comparison via supported merchant APIs (requires API key)",
            "Clear labels for verified, unavailable, and manually entered prices",
            "Transparent value scoring using only comparable data",
        ],
        "integration_note": "External API credentials (Google Maps Platform and product-search API) are not configured yet.",
    },
    "assistant": {
        "title": "AI Assistant",
        "phase": "Phase 4",
        "icon": "sparkles",
        "description": "Ask natural-language questions about your own spending, savings, and categories.",
        "features": [
            "Answers computed strictly from the logged-in user's records",
            "LLM API integration when credentials are configured",
            "Transparent rule-based fallback for core calculations when no LLM key is set",
            "Clear separation between calculated facts and suggestions",
        ],
        "integration_note": "No LLM API key is configured yet.",
    },
    "reports": {
        "title": "Reports",
        "phase": "Phase 3",
        "icon": "file-text",
        "description": "Export monthly or custom date-range financial summaries as downloadable PDF and Excel files.",
        "features": [
            "PDF exports generated with ReportLab",
            "Excel exports generated with OpenPyXL",
            "Income, expense, savings, and category breakdowns",
            "Transaction history and budget summaries from real data",
        ],
    },
    "notifications": {
        "title": "Notifications",
        "phase": "Phase 2",
        "icon": "bell",
        "description": "Stay informed with budget alerts, recurring reminders, savings updates, and optional WhatsApp notifications.",
        "features": [
            "In-app read/unread notification center",
            "Budget 80% warning and exceeded alerts",
            "Recurring payment and savings reminders",
            "WhatsApp integration settings (requires Twilio or WhatsApp Business API credentials)",
        ],
        "integration_note": "WhatsApp provider credentials are not configured yet.",
    },
    "settings": {
        "title": "Settings",
        "phase": "Phase 2",
        "icon": "settings",
        "description": "Manage your profile, password, currency, date format, custom categories, and WhatsApp preferences.",
        "features": [
            "Profile updates and change-password workflow",
            "Currency (INR default) and date format preferences",
            "Custom expense category management (already available on the Expenses page!)",
            "Notification and WhatsApp opt-in controls",
        ],
    },
}
