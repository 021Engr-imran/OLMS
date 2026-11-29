# OLMS - Online Library Management System

OLMS is a Flask, SQLite, and HTML/CSS library management application with separate Admin, Librarian, and Member workflows. It preserves the existing database, `B-<book-id>.<copy-number>` copy identifiers, staff/member accounts, and loan history.

## Features

### Roles

| Capability | Admin | Librarian | Member |
|---|---:|---:|---:|
| Admin dashboard | Yes | No | No |
| Librarian dashboard | Yes | Yes | No |
| Member dashboard | No | No | Yes |
| Add/edit/deactivate books and copies | No | Yes | No |
| Register/manage borrowers | No | Yes | No |
| Create/suspend Librarian accounts and reset their passwords | Yes | No | No |
| Administrative settings and audit log | Yes | No | No |
| Issue and return books | No | Yes | No |
| Search copy IDs, catalogue, and Student IDs | No | Yes | Catalogue only |
| View own loans and fines | Own account only | All operational records | Own account only |

Every protected route checks the session and the staff account's current database role and active status. Librarians cannot access Admin settings, staff management, audit, security event, or backup endpoints by entering their URLs directly.

### Operations

- Issue using Book Copy ID and Student ID.
- Search available copies and active Student records.
- Automatic borrowing duration from the library settings.
- Borrowing-limit enforcement.
- Atomic issue and return transactions.
- Return without blocking on unpaid fines.
- Fine calculation for overdue active or returned loans.
- Separate fine clearance and lost-book fee handling.
- Student, book title, author, book-code, and copy-ID searches.
- Admin oversight dashboard with librarian status, system-wide title/copy/availability/loan totals, recent Librarian activities, and security events.
- Librarian operational dashboard with title/copy/availability/loan/fine totals.
- Inventory, member, staff, loan, return, overdue, and audit views.
- Admin-controlled fine rate, borrowing duration, borrowing limit, and lost-book fee.
- Login success/failure/logout security events.
- Audit entries for book, borrower, staff, settings, fine, issue, return, and loss actions.

### Physical copy identification

Examples remain:

```text
B-1.1
B-1.2
B-2.1
```

The full copy code is derived from the existing book code and copy number. The internal copy row ID is not used as the primary librarian identifier.

## Important files

| Path | Purpose |
|---|---|
| `app.py` | Flask routes, authorization, database migrations, loans, returns, fines, and settings |
| `SCHEMA` | Base SQLite schema |
| `templates/` | Role dashboards and workflow pages |
| `static/style.css` | Responsive shared styling |
| `tests/test_lms_requirements.py` | Regression and feature tests |
| `instance/olms.sqlite3` | Application database |
| `instance/secret.key` | Flask session key |

Do not commit `instance/`, session keys, or real student data.

## Setup on Windows

Python 3.10 or newer is recommended.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open:

```text
http://127.0.0.1:5000
```

Database initialization creates the single primary Admin account. Only Admin can create Librarian accounts through Librarian Management.

## Primary Admin

The database initialization creates and maintains this built-in primary Admin account:

```text
Username: mustafa
Password: mustafa32
```

The `mustafa` account is reserved as the only Admin. It cannot be registered as a Librarian or deactivated. Admins manage staff access, settings, reports, audit/security events, and database backups; they do not have Librarian book, borrower, or lending routes. Admin registration is disabled. Change the initial password from **Change Password** after first login, especially before any deployment.

On migration, other Admin-role accounts are converted to suspended Librarian accounts rather than deleted, so historic loans and audit references remain intact. They cannot sign in until an Admin explicitly reactivates them.

## Running tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The suite uses a temporary SQLite database and does not modify `instance/olms.sqlite3`.

## Database and backup

The application automatically migrates missing tables and columns when `init_db()` runs. Before an upgrade:

1. Stop the server.
2. Copy the entire `instance/` directory.
3. Start the server.
4. Verify books, copies, members, staff, and loans.

A backup named `olms.sqlite3.pre-release4-backup` may be present after upgrading this release. Keep it until migration verification is complete.

SQLite WAL mode and busy timeout are enabled. Keep transactions short and run one OLMS process for normal classroom use. SQLite may be sufficient for this scale, but a server deployment with sustained hundreds of concurrent writers should be load-tested and then evaluated for PostgreSQL.

## Fine testing

1. Log in as Admin and open **Settings**.
2. Open **Settings**.
3. Set **Fine per overdue day**, for example `7`.
4. Use a database test loan or temporarily set an existing loan's `due_at` to a past timestamp.
5. Refresh the Librarian dashboard or loan page.
6. Confirm:

```text
Fine = overdue days × configured fine rate
```

Example:

```text
3 overdue days × Rs. 7 = Rs. 21
```

For a loan returned on time, expected fine is `0`. For a returned overdue loan, the fine is calculated using the actual `returned_at` timestamp. Clearing a fine marks only that loan paid and is restricted to Admin.

Example direct SQLite verification using a development copy:

```sql
UPDATE loans
SET due_at = '2026-01-01 00:00:00',
    returned_at = NULL,
    fine_paid = 0
WHERE id = 1;
```

Then refresh the dashboard. Restore the original loan values afterward.

## Lost books

When a copy is lost:

1. Open the loan record.
2. Select **Mark Lost**.
3. The copy is flagged lost and excluded from available inventory.
4. The active loan is closed.
5. `lost_at`, `lost_by`, and the configured lost-book fee are recorded.
6. The loss entry remains visible in the loan/audit history.

Lost-copy handling does not automatically replace the physical copy or waive the loss fee. An Admin should use the fine/fee workflow and optionally add replacement inventory.

## Security notes

- Passwords use Werkzeug secure password hashes.
- Sessions use HTTP-only, SameSite cookies and a persistent secret key.
- CSRF protection applies to POST forms outside test mode.
- Staff and member roles are checked by backend route decorators.
- SQL values are parameterized.
- Sensitive data is scoped to the authenticated role/member.
- Audit records are append-only from application routes and have no delete route.

The Admin can download a consistent SQLite database backup from the navigation. Store backups securely because they contain borrower information and password hashes. For a public deployment, add HTTPS, secure reverse-proxy headers, authentication throttling, off-site backup retention, and application-level logging.

## Not yet verified

This project has not undergone an external penetration test or a large-scale Locust/k6 run. A 1,000-user registration count does not equal 1,000 simultaneous users. Concurrent issue/return behavior is protected by SQLite transactions and busy timeout, but sustained production concurrency should be measured before claiming large-scale support.
