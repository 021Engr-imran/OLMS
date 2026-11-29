# Online Library Management System (OLMS)

A Flask-based Online Library Management System with separate Admin, Librarian, and Student/Member portals. The application uses SQLite for persistent storage and supports book catalogue management, physical book copies, borrowing, returns, overdue fines, lost-book records, staff/member accounts, audit logs, security events, and database backups.

> **Project inspection note:** This README is based on the supplied `app.py`. The HTML templates, static assets, dependency list, and any deployment configuration were not included with that upload. Add or verify those files before treating this as a complete, ready-to-deploy project.

## 1. Main Features

### Admin
- Admin login and password-protected access.
- Create librarian accounts.
- Activate or suspend librarian accounts.
- Reset librarian passwords.
- Manage library settings:
  - Borrowing period (days).
  - Fine per overdue day.
  - Maximum number of books per student.
  - Lost-book fee.
- View audit logs and security events.
- Download an SQLite database backup.
- Set or reset student login credentials.

### Librarian
- Add books and register multiple physical copies.
- Edit book title and author.
- Activate/deactivate catalogue entries.
- Add or delete eligible physical copies.
- Register, activate, deactivate, and delete student/member records.
- Issue books using a book-copy code and student ID.
- View loans, search by copy code, and process returns.
- View overdue loans and their calculated fines.
- Mark an unreturned book as lost.

### Student / Member
- Sign in using a student ID or username and password.
- Search active books by title or author.
- View currently borrowed books, due dates, and calculated overdue fines.
- View returned-book history.

## 2. Technology Stack

- **Backend:** Python, Flask
- **Database:** SQLite
- **Authentication:** Werkzeug password hashing
- **Frontend:** Jinja2 HTML templates (referenced by the Flask application)
- **Other Python modules:** `sqlite3`, `datetime`, `pathlib`, `secrets`, `tempfile`, `math`, `io`, `os`, and `functools`

## 3. Requirements

- Python 3.9 or later is recommended.
- Flask
- Werkzeug (installed as a Flask dependency)

Install the main dependency:

```bash
python -m pip install Flask
```

For a reproducible setup, create a `requirements.txt` after confirming the versions used by your environment. The uploaded source did not include a dependency lock file.

## 4. Project Structure

The following is the expected structure inferred from the template names referenced in `app.py`. Confirm that these files exist in your project folder.

```text
online-library-management-system/
│
├── app.py
├── requirements.txt              # Create this file for reproducible installs
│
├── templates/
│   ├── login.html
│   ├── member_login.html
│   ├── catalogue.html
│   ├── add_book.html
│   ├── book_details.html
│   ├── members.html
│   ├── member_credentials.html
│   ├── admin_loans.html
│   ├── admin_dashboard.html
│   ├── librarian_dashboard.html
│   ├── member_dashboard.html
│   ├── register.html
│   ├── settings.html
│   ├── audit.html
│   ├── security_events.html
│   └── change_password.html
│
├── static/                       # Include if your templates use CSS/JS/images
│
└── instance/                     # Created automatically by app.py
    ├── olms.sqlite3              # SQLite database, created automatically
    └── secret.key                # Flask session secret, created automatically
```

The `templates/` files are required by the `render_template()` calls. The `static/` directory is optional from what can be confirmed in the supplied Python file, but may be needed by your HTML/CSS/JavaScript.

## 5. Installation and Run

1. Open a terminal in the project directory.
2. (Optional but recommended) Create and activate a virtual environment:

   **Windows**
   ```powershell
   python -m venv .venv
   .venv\Scripts\activate
   ```

   **macOS / Linux**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

3. Install Flask:

   ```bash
   python -m pip install Flask
   ```

4. Ensure the `templates/` directory and all referenced HTML templates are present.
5. Start the application:

   ```bash
   python app.py
   ```

6. Open the local address printed by the application:

   ```text
   http://127.0.0.1:5000
   ```

The application creates the `instance/` directory, SQLite database, secret key, and database tables during initialization.

## 6. Initial Admin Account

The supplied `app.py` initializes a primary administrator account:

| Field | Initial value |
|---|---|
| Username | `mustafa` |
| Password | `mustafa32` |

**Security warning:** Change the initial password immediately after the first login. Do not deploy the application with the default credentials. The code also reserves this username for the primary administrator.

## 7. Borrowing Period and Overdue Fine

The application stores the borrowing period and daily fine in the SQLite `settings` table.

The defaults inserted by the supplied code are:

| Setting | Default |
|---|---:|
| Borrowing period | 14 days |
| Fine per overdue day | 10 |
| Maximum active loans per student | 5 |
| Lost-book fee | 500 |

An administrator can change these values from the **Library Settings** page. The borrowing period is validated between 1 and 90 days.

### If the intended borrowing period is 30 days

Set **Borrowing Period** to `30` in Admin → Library Settings before issuing the book. The due date is calculated when the book is issued:

```python
due_date = datetime.now() + timedelta(days=borrow_days)
```

This means the 30-day period applies to new loans issued after the setting is changed. It does not automatically rewrite the due dates of books that were already issued.

### How the current fine calculation works

The code calculates the fine using:

```python
overdue_days = max((reference_dt - due_dt).days, 0)
fine = overdue_days * fine_per_day
```

- For a book that has not yet been returned, `reference_dt` is the current server time.
- For a returned book, `reference_dt` is its recorded return time.
- The calculation uses completed 24-hour periods because Python's `timedelta.days` drops the fractional part.
- No fine is charged while the reference time is before the due timestamp.
- The fine is multiplied by the configured daily rate.

**Example using a 30-day loan and the default rate of 10 currency units/day:**

| Return timing | Completed overdue days | Fine |
|---|---:|---:|
| On or before due time | 0 | 0 |
| 1 day after due time | 1 | 10 |
| 3 days after due time | 3 | 30 |
| 7 days after due time | 7 | 70 |
| 10 days after due time | 10 | 100 |

For example, if a student borrows a book on 1 January with a 30-day period, its due timestamp is 31 January at approximately the same time of day. If it is returned three full days after that due timestamp, the overdue fine is 3 × 10 = 30.

### Important fine-handling limitations found in the supplied code

1. **The default is 14 days, not 30.** You must change the setting to 30 if that is your intended policy.
2. **The fine is calculated, not automatically collected.** The `fine_paid` flag can be set through the “fine-cleared” action. The supplied code does not show a payment gateway, cash transaction record, receipt, or payment history.
3. **Partial overdue days are not rounded up.** For example, returning 23 hours after the due timestamp produces zero completed overdue days. If your policy charges for every started late calendar day, the calculation needs to be changed.
4. **The lost-book fee is not included in `get_loan_outstanding_fine()`.** Although the lost-book fee is saved in `loss_fee`, the common outstanding-fine calculation only calculates overdue days × daily fine. The dashboard's outstanding total therefore does not reliably include the lost-book fee.
5. **The fine rate is configurable.** The default is 10 per completed overdue day; the currency is not specified in the Python source.

## 8. Database Overview

The supplied application creates and uses these main SQLite tables:

- `staff` — administrator and librarian accounts, roles, and account status.
- `members` — student/member records and login credentials.
- `books` — book titles, authors, catalogue codes, and active status.
- `copies` — individual physical copies and availability/lost status.
- `loans` — issue date, due date, return date, staff records, and fine status.
- `settings` — configurable library policy values.
- `audit_logs` — recorded administrative and librarian actions.
- `security_events` — successful and failed login/logout events.

The database is stored at `instance/olms.sqlite3`.

## 9. Security and Operational Notes

The supplied code includes password hashing, role-based route decorators, session cookie settings, CSRF checks for POST requests, parameterized SQL queries, foreign-key enforcement, audit logging, security-event logging, and an admin database-backup route.

Before public or production deployment:

- Replace the initial administrator password.
- Use HTTPS and secure cookie settings appropriate to the deployment environment.
- Set a strong, private Flask secret key and protect the `instance/` directory.
- Use a production WSGI server rather than Flask's development server.
- Review account recovery, rate limiting, and login lockout requirements.
- Test all role permissions and all form submissions.
- Back up the SQLite database regularly.
- Review the lost-book fee and fine-payment workflow so the displayed balances match the institution's actual payment records.

The supplied application binds to `127.0.0.1`, so it listens only on the local machine by default.

## 10. Current Verification Status

The supplied `app.py` was checked for Python syntax and passed `py_compile`. This confirms that Python can compile the file; it does **not** confirm that the complete website runs correctly. The HTML templates, static files, browser behavior, and end-to-end database workflows were not included in the upload and therefore could not be fully tested.

Recommended tests:
- Admin and librarian login/logout.
- Student login and credential reset.
- Add/edit/deactivate books and manage copies.
- Issue a book and verify its due timestamp.
- Return on time, return late, and verify the fine.
- Verify that changing the borrowing period affects only new loans.
- Clear a fine and verify the displayed outstanding balance.
- Mark a book lost and verify the loss fee is displayed and accounted for.
- Check borrowing limits, inactive accounts, and unavailable copies.
- Download and restore a database backup.

## 11. License

No license information was included in the supplied source. Add a license file if you intend to distribute this project.
