# OLMS - Online Library Management System

OLMS Release 2 is a Flask and SQLite library management application for
administering staff, members, books, book copies, loans, returns, fines, and
audit records.

## Features

- Three staff/member roles: primary Admin, Librarian, and Borrower
- Librarian and member account management
- Book catalogue and individual copy tracking
- Fast issue and return workflows
- Borrowing limits and configurable loan periods
- Overdue fines, lost-book handling, and fine payment tracking
- Audit logs and security event logs
- Admin database backup and restore

## Windows Setup

From the project folder:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open <http://127.0.0.1:5000>.

The virtual environment and database are local to this installation. The
default database file is `instance/olms.sqlite3`.

## Initial Login

The primary Admin account is created automatically when the database is
initialized:

- Username: `mustafa`
- Password: `mustafa32`

Change the initial password after signing in.

Staff and Librarian accounts can be created by the Admin under the Librarian
Management page. Librarians can manage books and members and process loans.

## Registering a Student

1. Sign in as a Librarian.
2. Open **Members** in the Librarian navigation bar.
3. Enter the student's name.
4. Enter the **Student ID** into the Student ID field.
5. Set the member to **Active** and register the member.

The Student ID is a text identifier that you assign, for example `2024001`,
`188`, or `STU-001`. It must match exactly what was entered during
registration.

The database also has an internal numeric **Member ID**, such as `1`, `2`, or
`M-1`. This is an internal database value and is **not** the Student ID used
when issuing a book.

After registration, the Members page shows both values:

| Column | Value | Used for issue lookup? |
|---|---|---|
| Member ID | `M-1` | No |
| Student ID | `2024001` | Yes |

## How to Issue a Book

1. Sign in as a Librarian.
2. Open **Loans**.
3. Under **Fast Issue**, enter the **Book Copy ID**, for example `B-12.1`.
4. Enter the student's exact registered **Student ID**, for example `2024001`.
5. Confirm the member name shown under the Student ID field.
6. Select **ISSUE BOOK**.

A random number does not identify a student unless it has already been
registered as that student's Student ID. If the form says `Student ID not
found`, register the student or enter the exact Student ID shown on the
Members page. Student IDs are case-sensitive in the member lookup.

A book copy can be identified from its displayed copy code, such as `B-12.1`.
Use the Book Copy ID shown for that specific copy, not the numeric copy database
ID unless the issue workflow explicitly asks for it.

## Member Login

An Admin can set a member password from the Members page. Member credentials
use the registered Student ID and an eight-digit numeric password.

## Loan Rules

Default settings include:

- Borrowing period: 14 days
- Borrowing limit: 5 active loans per member
- Fine rate: configured in Admin settings

The Admin can change borrowing period, borrowing limit, fine settings, and
other system settings.

## Database

The application stores data in:

```text
instance/olms.sqlite3
```

Keep `instance/secret.key` with the database deployment. It is used to sign
session cookies. Do not replace or delete it while active sessions need to
remain valid.

An Admin can create and download a database backup from **Admin > Backup**.

To inspect the registered Student IDs directly with SQLite:

```powershell
python -c "import sqlite3; c=sqlite3.connect(r'instance/olms.sqlite3'); print(c.execute('SELECT id, student_id, name, active FROM members').fetchall())"
```

## Running Tests

Use a separate temporary database in the test suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Project Structure

```text
app.py                 Flask application and SQLite schema
templates/             HTML templates
static/style.css       Application styles
instance/olms.sqlite3  Application database
tests/                 Automated unittest suite
START_HERE.md          Short getting-started guide
requirements.txt       Python dependencies
```
