# IT Service Management (ITSM) Ticketing System

A lightweight web-based IT helpdesk ticketing system built with **Flask** and **SQLite**. Users can submit support tickets and administrators can manage, categorize, prioritize, and resolve them through a clean dashboard.

---

## Features

- **User Authentication** — Role-based login for `admin` and `employee` users
- **Ticket Submission** — Users submit tickets with title, description, name, email, and phone
- **Auto-Classification** — Keyword-based classifier automatically assigns category and priority to each ticket
- **Admin Dashboard** — View, filter, update status/category/priority of all tickets
- **Soft Delete & Trash** — Deleted tickets move to a trash bin and are auto-purged after 15 days
- **Restore Tickets** — Admins can restore tickets from trash before they are permanently deleted

---

## Tech Stack

| Layer     | Technology          |
|-----------|---------------------|
| Backend   | Python 3, Flask     |
| Database  | SQLite (via Flask-SQLAlchemy) |
| Frontend  | HTML, Jinja2 templates |

---

## Project Structure

```
project/
├── app.py                  # Main Flask application
├── instance/
│   └── tickets.db          # SQLite database (auto-created)
└── templates/
    ├── base.html           # Base layout template
    ├── login.html          # Login page
    ├── submit_ticket.html  # Ticket submission form
    ├── dashboard.html      # Admin dashboard
    ├── trash.html          # Trash / deleted tickets view
    └── thank_you.html      # Confirmation page after submission
```

---

## Getting Started

### Prerequisites

- Python 3.8+
- pip

### Installation

1. **Clone the repository**
   ```bash
   git clone https://github.com/sushilach/IT-Service-Management-ITSM-ticketing-system.git
   cd IT-Service-Management-ITSM-ticketing-system
   ```

2. **Create and activate a virtual environment**
   ```bash
   python -m venv venv
   # Windows
   venv\Scripts\activate
   # macOS/Linux
   source venv/bin/activate
   ```

3. **Install dependencies**
   ```bash
   pip install flask flask-sqlalchemy
   ```

4. **Run the application**
   ```bash
   python app.py
   ```

5. **Open in browser**
   ```
   http://127.0.0.1:5000
   ```

---

## Demo Credentials

| Role     | Username   | Password   |
|----------|-----------|------------|
| Admin    | `admin`    | `admin`    |
| Employee | `employee` | `employee` |

> **Note:** These are demo credentials for local development only. Do not use in production.

---

## Auto-Classification Logic

When a ticket is submitted, the app automatically assigns a **category** and **priority** based on keywords in the title and description:

**Categories:** Hardware, Software, Network, Account, General

**Priority levels:**
- `Critical` — urgent, outage, emergency, crash, down, etc.
- `High` — error, problem, issue, asap, etc.
- `Medium` — everything else (default)

---

## Ticket Lifecycle

```
Submitted (Open) → In Progress → Resolved / Closed
                       ↓
                    Deleted → Trash (retained 15 days) → Auto-purged
```

---

## License

This project is for educational purposes.
