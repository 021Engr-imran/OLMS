"""OLMS Release 4: Staff & Member portals, Borrowing, Returns, Fines."""

from pathlib import Path
from functools import wraps
import io
import math
import os
import secrets
import sqlite3
import tempfile
from datetime import datetime, timedelta

from flask import (
    Flask, abort, flash, g, redirect,
    render_template, request, session, url_for, jsonify, send_file
)

from werkzeug.security import (
    check_password_hash, generate_password_hash
)


# =====================================================
# CONFIGURATION
# =====================================================

BASE = Path(__file__).resolve().parent
DATA = BASE / "instance"
DATA.mkdir(exist_ok=True)

SECRET_FILE = DATA / "secret.key"

if not SECRET_FILE.exists():
    SECRET_FILE.write_text(
        secrets.token_hex(32),
        encoding="utf-8"
    )

app = Flask(__name__)

app.config.update(
    SECRET_KEY=SECRET_FILE.read_text().strip(),
    DATABASE=str(DATA / "olms.sqlite3"),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=65536
)


# =====================================================
# DATABASE SCHEMA
# =====================================================

SCHEMA = """
CREATE TABLE IF NOT EXISTS staff (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL DEFAULT '',
    phone_number TEXT NOT NULL DEFAULT '',
    gender TEXT NOT NULL DEFAULT '',
    email TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    author TEXT NOT NULL,
    book_code TEXT UNIQUE,
    active INTEGER NOT NULL DEFAULT 1
        CHECK(active IN (0,1))
);

CREATE TABLE IF NOT EXISTS copies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL REFERENCES books(id),
    copy_number INTEGER,
    status TEXT NOT NULL DEFAULT 'available'
        CHECK(status IN ('available','on_loan'))
);

CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
        CHECK(active IN (0,1))
);
"""


# =====================================================
# DATABASE CONNECTION
# =====================================================

def db():
    if "db" not in g:
        g.db = sqlite3.connect(
            app.config["DATABASE"],
            timeout=10
        )

        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
        g.db.execute("PRAGMA busy_timeout=10000")
        g.db.execute("PRAGMA journal_mode=WAL")

    return g.db


@app.teardown_appcontext
def close_db(error=None):
    connection = g.pop("db", None)

    if connection is not None:
        connection.close()


# =====================================================
# DATABASE INITIALIZATION AND MIGRATION
# =====================================================

def init_db():

    with db() as conn:

        conn.executescript(SCHEMA)

        staff_columns = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(staff)"
            ).fetchall()
        }

        for column_name, column_type in {
            "full_name": "TEXT",
            "phone_number": "TEXT",
            "gender": "TEXT",
            "email": "TEXT",
            "created_at": "TEXT",
            "role": "TEXT",
            "active": "INTEGER"
        }.items():
            if column_name not in staff_columns:
                conn.execute(
                    f"ALTER TABLE staff ADD COLUMN {column_name} {column_type}"
                )

        conn.execute("UPDATE staff SET role='admin' WHERE role IS NULL OR role=''")
        conn.execute("UPDATE staff SET active=1 WHERE active IS NULL")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)

        mustafa = conn.execute(
            "SELECT id FROM staff WHERE lower(username)=lower('mustafa')"
        ).fetchone()
        if mustafa is None:
            conn.execute(
                """
                INSERT INTO staff(
                    username, password_hash, full_name, phone_number,
                    gender, email, role, active
                )
                VALUES(?,?,?,?,?,?,?,1)
                """,
                (
                    "mustafa",
                    generate_password_hash("mustafa32"),
                    "Mustafa",
                    "",
                    "",
                    "",
                    "admin",
                ),
            )
            mustafa_id = conn.execute(
                "SELECT id FROM staff WHERE lower(username)=lower('mustafa')"
            ).fetchone()["id"]
        else:
            mustafa_id = mustafa["id"]
            conn.execute(
                """
                UPDATE staff
                SET role='admin',
                    active=1,
                    username='mustafa',
                    full_name='Mustafa'
                WHERE id=?
                """,
                (mustafa_id,),
            )

        primary_password_migration = conn.execute(
            "SELECT value FROM settings WHERE key='primary_admin_password_initialized'"
        ).fetchone()
        if primary_password_migration is None:
            conn.execute(
                "UPDATE staff SET password_hash=? WHERE id=?",
                (generate_password_hash("mustafa32"), mustafa_id),
            )
            conn.execute(
                """
                INSERT INTO settings(key, value)
                VALUES('primary_admin_password_initialized', '1')
                """
            )

        conn.execute(
            """
            UPDATE staff
            SET role='librarian', active=0
            WHERE role='admin' AND lower(username)!='mustafa'
            """
        )
        member_columns = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(members)"
            ).fetchall()
        }

        if "username" not in member_columns:
            conn.execute(
                "ALTER TABLE members ADD COLUMN username TEXT"
            )

        if "password_hash" not in member_columns:
            conn.execute(
                "ALTER TABLE members ADD COLUMN password_hash TEXT"
            )

        if "student_id" not in member_columns:
            conn.execute(
                "ALTER TABLE members ADD COLUMN student_id TEXT DEFAULT ''"
            )

        conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
            idx_members_username
            ON members(username)
            WHERE username IS NOT NULL
        """)

        book_columns = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(books)"
            ).fetchall()
        }

        if "edition" in book_columns:
            conn.execute("ALTER TABLE books DROP COLUMN edition")

        if "book_code" not in book_columns:
            conn.execute("ALTER TABLE books ADD COLUMN book_code TEXT")

        conn.execute(
            """
            UPDATE books
            SET book_code = 'B-' || id
            WHERE book_code IS NULL OR book_code = ''
            """
        )

        conn.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
            idx_books_book_code
            ON books(book_code)
            WHERE book_code IS NOT NULL
        """)

        copy_columns = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(copies)"
            ).fetchall()
        }

        if "lost" not in copy_columns:
            conn.execute("ALTER TABLE copies ADD COLUMN lost INTEGER NOT NULL DEFAULT 0")

        if "copy_number" not in copy_columns:
            conn.execute("ALTER TABLE copies ADD COLUMN copy_number INTEGER")

        copy_numbers = {
            row["book_id"]: row["max_copy_number"]
            for row in conn.execute(
                """
                SELECT book_id, MAX(copy_number) AS max_copy_number
                FROM copies
                WHERE copy_number IS NOT NULL
                GROUP BY book_id
                """
            ).fetchall()
        }
        unnumbered_copies = conn.execute(
            """
            SELECT id, book_id
            FROM copies
            WHERE copy_number IS NULL
            ORDER BY book_id, id
            """
        ).fetchall()
        for copy in unnumbered_copies:
            copy_number = copy_numbers.get(copy["book_id"], 0) + 1
            conn.execute(
                "UPDATE copies SET copy_number=? WHERE id=?",
                (copy_number, copy["id"])
            )
            copy_numbers[copy["book_id"]] = copy_number

        conn.executescript("""
            CREATE UNIQUE INDEX IF NOT EXISTS
            idx_copies_book_number
            ON copies(book_id, copy_number);

            CREATE TRIGGER IF NOT EXISTS
            trg_copies_assign_number
            AFTER INSERT ON copies
            WHEN NEW.copy_number IS NULL
            BEGIN
                UPDATE copies
                SET copy_number = (
                    SELECT COALESCE(MAX(copy_number), 0) + 1
                    FROM copies
                    WHERE book_id=NEW.book_id AND id != NEW.id
                )
                WHERE id=NEW.id;
            END;
        """)

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS loans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                copy_id INTEGER NOT NULL REFERENCES copies(id),
                member_id INTEGER NOT NULL REFERENCES members(id),
                borrowed_at TEXT NOT NULL
                    DEFAULT (datetime('now')),
                due_at TEXT NOT NULL,
                returned_at TEXT,
                issued_by INTEGER NOT NULL REFERENCES staff(id),
                fine_paid INTEGER NOT NULL DEFAULT 0
                    CHECK(fine_paid IN (0,1))
            );

            CREATE UNIQUE INDEX IF NOT EXISTS
            idx_one_open_loan_per_copy
            ON loans(copy_id)
            WHERE returned_at IS NULL;
        """)

        loan_info = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(loans)"
            ).fetchall()
        }

        if "fine_paid" not in loan_info:
            conn.execute(
                "ALTER TABLE loans ADD COLUMN fine_paid INTEGER NOT NULL DEFAULT 0"
            )

        loan_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(loans)").fetchall()
        }
        for column_name, column_sql in {
            "returned_by": "INTEGER",
            "lost_at": "TEXT",
            "lost_by": "INTEGER",
            "loss_fee": "REAL",
        }.items():
            if column_name not in loan_columns:
                conn.execute(f"ALTER TABLE loans ADD COLUMN {column_name} {column_sql}")

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            INSERT OR IGNORE INTO settings(key, value) VALUES ('borrow_days', '14');
            INSERT OR IGNORE INTO settings(key, value) VALUES ('fine_per_day', '10');
            INSERT OR IGNORE INTO settings(key, value) VALUES ('borrowing_limit', '5');
            INSERT OR IGNORE INTO settings(key, value) VALUES ('lost_book_fee', '500');

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor_id INTEGER,
                actor_role TEXT NOT NULL DEFAULT '',
                action TEXT NOT NULL,
                record_type TEXT NOT NULL DEFAULT '',
                record_id TEXT NOT NULL DEFAULT '',
                details TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS security_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL DEFAULT '',
                event TEXT NOT NULL,
                ip_address TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );

            CREATE INDEX IF NOT EXISTS idx_books_title ON books(title);
            CREATE INDEX IF NOT EXISTS idx_books_author ON books(author);
            CREATE INDEX IF NOT EXISTS idx_copies_status ON copies(status);
            CREATE INDEX IF NOT EXISTS idx_members_student_id ON members(student_id);
            CREATE INDEX IF NOT EXISTS idx_members_name ON members(name);
            CREATE INDEX IF NOT EXISTS idx_loans_member ON loans(member_id);
            CREATE INDEX IF NOT EXISTS idx_loans_copy ON loans(copy_id);
            CREATE INDEX IF NOT EXISTS idx_loans_due ON loans(due_at);
            CREATE INDEX IF NOT EXISTS idx_loans_open ON loans(returned_at);
            CREATE INDEX IF NOT EXISTS idx_staff_role ON staff(role);
            CREATE INDEX IF NOT EXISTS idx_security_events_created
                ON security_events(created_at);
            CREATE INDEX IF NOT EXISTS idx_audit_actor_time
                ON audit_logs(actor_role, created_at);
        """)

        conn.execute(
            "UPDATE staff SET created_at = datetime('now') WHERE created_at IS NULL OR created_at = ''"
        )
        conn.execute(
            "UPDATE staff SET full_name = username WHERE full_name IS NULL OR full_name = ''"
        )
        conn.execute(
            "UPDATE staff SET phone_number = '' WHERE phone_number IS NULL"
        )
        conn.execute(
            "UPDATE staff SET gender = '' WHERE gender IS NULL"
        )
        conn.execute(
            "UPDATE staff SET email = '' WHERE email IS NULL"
        )

        conn.commit()


# Initialize database
with app.app_context():
    init_db()


# =====================================================
# CSRF PROTECTION
# =====================================================

def csrf_token():

    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(32)

    return session["csrf"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def protect_forms():

    if app.config.get("TESTING"):
        return

    if request.method == "POST":

        expected = session.get("csrf", "")
        supplied = request.form.get("csrf_token", "")

        if (
            not expected
            or not secrets.compare_digest(
                expected.encode(),
                supplied.encode()
            )
        ):
            abort(
                400,
                "Form expired. Reload the page and try again."
            )


# =====================================================
# AUTHORIZATION DECORATORS
# =====================================================

def admin_required(function):

    @wraps(function)
    def wrapped(*args, **kwargs):

        if session.get("role") != "admin":
            return redirect(url_for("login"))

        staff_id = session.get("staff_id")
        staff = db().execute(
            "SELECT role, active FROM staff WHERE id=?",
            (staff_id,),
        ).fetchone()
        if not staff or staff["role"] != "admin" or staff["active"] != 1:
            session.clear()
            return redirect(url_for("login"))

        return function(*args, **kwargs)

    return wrapped


def librarian_required(function):

    @wraps(function)
    def wrapped(*args, **kwargs):

        if session.get("role") != "librarian":
            return redirect(url_for("login"))

        staff_id = session.get("staff_id")
        staff = db().execute(
            "SELECT role, active FROM staff WHERE id=?",
            (staff_id,),
        ).fetchone()
        if not staff or staff["role"] != "librarian" or staff["active"] != 1:
            session.clear()
            return redirect(url_for("login"))

        return function(*args, **kwargs)

    return wrapped


def member_required(function):

    @wraps(function)
    def wrapped(*args, **kwargs):

        if session.get("role") != "member":
            return redirect(url_for("login"))

        return function(*args, **kwargs)

    return wrapped


# =====================================================
# COMMON HELPER FUNCTIONS
# =====================================================

def field(name, required=True, maximum=160):

    value = request.form.get(name, "").strip()

    if required and not value:
        raise ValueError(
            f"{name.title()} is required."
        )

    if len(value) > maximum:
        raise ValueError(
            f"{name.title()} must be {maximum} characters or fewer."
        )

    return value


def get_book(book_id):

    row = db().execute(
        "SELECT * FROM books WHERE id=?",
        (book_id,)
    ).fetchone()

    if row is None:
        abort(404)

    return row


def get_member(member_id):

    row = db().execute(
        "SELECT * FROM members WHERE id=?",
        (member_id,)
    ).fetchone()

    if row is None:
        abort(404)

    return row


def generate_book_code(book_id):
    return f"B-{book_id}"


def get_setting(key, default):
    row = db().execute(
        "SELECT value FROM settings WHERE key=?",
        (key,),
    ).fetchone()
    if not row:
        return default
    try:
        return int(row["value"])
    except (TypeError, ValueError):
        try:
            return float(row["value"])
        except (TypeError, ValueError):
            return default


def audit(action, record_type="", record_id="", details=""):
    db().execute(
        """
        INSERT INTO audit_logs(actor_id, actor_role, action, record_type, record_id, details)
        VALUES(?,?,?,?,?,?)
        """,
        (
            session.get("staff_id") or session.get("member_id"),
            session.get("role", ""),
            action,
            record_type,
            str(record_id),
            details,
        ),
    )


def get_loan_outstanding_fine(loan):
    if loan is None:
        return 0

    if loan["fine_paid"]:
        return 0

    due_at = loan["due_at"]
    if not due_at:
        return 0

    due_dt = datetime.fromisoformat(due_at)
    if loan["returned_at"]:
        reference_dt = datetime.fromisoformat(loan["returned_at"])
    else:
        reference_dt = datetime.now()

    overdue_days = max((reference_dt - due_dt).days, 0)
    return overdue_days * get_setting("fine_per_day", 10)


# =====================================================
# AUTHENTICATION ROUTES
# =====================================================

def record_security_event(username, event):
    db().execute(
        """
        INSERT INTO security_events(username, event, ip_address)
        VALUES(?,?,?)
        """,
        (
            (username or "")[:160],
            event,
            request.remote_addr or "",
        ),
    )


@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":
        username = request.form.get("username", "").strip()

        staff = db().execute(
            "SELECT * FROM staff WHERE username=?",
            (username,)
        ).fetchone()

        if staff and staff["active"] == 1 and check_password_hash(
            staff["password_hash"],
            request.form.get("password", "")
        ):
            record_security_event(username, "Staff login succeeded")
            db().commit()

            session.clear()

            session.update(
                role=(staff["role"] or "admin"),
                staff_id=staff["id"],
                username=staff["username"],
                full_name=staff["full_name"] or staff["username"]
            )
            if staff["role"] == "librarian":
                return redirect(url_for("librarian_dashboard"))
            return redirect(url_for("admin_dashboard"))

        record_security_event(username, "Staff login failed")
        db().commit()
        flash("Incorrect staff username or password.")

    return render_template(
        "login.html",
        title="OLMS"
    )


@app.route("/register", methods=["GET", "POST"])
@admin_required
def register():

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        full_name = request.form.get("full_name", "").strip()
        phone_number = request.form.get("phone_number", "").strip()
        gender = request.form.get("gender", "").strip()
        email = request.form.get("email", "").strip()
        requested_role = request.form.get("role", "librarian").strip()

        if requested_role != "librarian":
            flash("Only Librarian accounts can be created here.")
            return redirect(url_for("register"))

        if username.lower() == "mustafa":
            flash("The Mustafa account is reserved for the primary Admin.")
            return redirect(url_for("register"))

        if not username:
            flash("Username is required.")
        elif len(password) < 8:
            flash("Password must be at least 8 characters.")
        elif not full_name:
            flash("Full name is required.")
        elif not phone_number:
            flash("Phone number is required.")
        elif not gender:
            flash("Gender is required.")
        else:
            try:
                with db():
                    db().execute(
                        """
                        INSERT INTO staff(
                            username,
                            password_hash,
                            full_name,
                            phone_number,
                            gender,
                            email,
                            role,
                            active
                        )
                        VALUES(?,?,?,?,?,?,?,?)
                        """,
                        (
                            username,
                            generate_password_hash(password),
                            full_name,
                            phone_number,
                            gender,
                            email or "",
                            "librarian",
                            1
                        )
                    )
                    audit("Staff account created", "staff", username)
                flash("Staff account created successfully.")
                return redirect(url_for("register"))
            except sqlite3.IntegrityError:
                flash("Username already exists.")

    staff_rows = db().execute(
        "SELECT id, username, full_name, role, active, created_at "
        "FROM staff ORDER BY id DESC"
    ).fetchall()
    return render_template(
        "register.html",
        title="Manage Staff",
        staff_rows=staff_rows,
    )


@app.route("/member/login", methods=["GET", "POST"])
def member_login():
    if request.method == "POST":
        identifier = request.form.get("student_id", request.form.get("username", "")).strip()
        password = request.form.get("password", "")
        member = db().execute(
            """
            SELECT * FROM members
            WHERE (username=? OR student_id=?)
            AND active=1
            """,
            (identifier, identifier),
        ).fetchone()
        if member and member["password_hash"] and check_password_hash(member["password_hash"], password):
            record_security_event(identifier, "Member login succeeded")
            db().commit()
            session.clear()
            session.update(
                role="member",
                member_id=member["id"],
                username=member["student_id"] or str(member["id"]),
                full_name=member["name"],
            )
            return redirect(url_for("member_dashboard"))
        record_security_event(identifier, "Member login failed")
        db().commit()
        flash("Incorrect Student ID or password.")
    return render_template("member_login.html", title="Member Login")


@app.post("/logout")
def logout():
    if session.get("role") in ("admin", "librarian", "member"):
        record_security_event(
            session.get("username", ""),
            f"{session.get('role').title()} logout",
        )
        db().commit()

    session.clear()

    return redirect(url_for("login"))


@app.route("/account/password", methods=["GET", "POST"])
def change_staff_password():
    if session.get("role") not in ("admin", "librarian"):
        return redirect(url_for("login"))
    staff = db().execute(
        "SELECT id, username, password_hash, role, active FROM staff WHERE id=?",
        (session.get("staff_id"),),
    ).fetchone()
    if not staff or staff["role"] != session.get("role") or not staff["active"]:
        session.clear()
        return redirect(url_for("login"))

    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirmation = request.form.get("confirm_password", "")
        if not check_password_hash(staff["password_hash"], current_password):
            flash("Current password is incorrect.")
        elif len(new_password) < 8:
            flash("New password must be at least 8 characters.")
        elif new_password != confirmation:
            flash("New password confirmation does not match.")
        else:
            with db():
                db().execute(
                    "UPDATE staff SET password_hash=? WHERE id=?",
                    (generate_password_hash(new_password), staff["id"]),
                )
                audit("Staff password changed", "staff", staff["id"],
                      "User changed their own password")
            flash("Password changed successfully.")
            return redirect(url_for(
                "admin_dashboard" if staff["role"] == "admin"
                else "librarian_dashboard"
            ))
    return render_template("change_password.html", title="Change Password")


# =====================================================
# LIBRARIAN: BOOK CATALOGUE
# =====================================================

@app.get("/")
@librarian_required
def catalogue():

    query = request.args.get(
        "q", ""
    ).strip()

    inactive = request.args.get(
        "inactive"
    ) == "1"

    books = db().execute(
        """
        SELECT b.*,

        (
            SELECT COUNT(*)
            FROM copies c
            WHERE c.book_id=b.id
        ) AS total,

        (
            SELECT COUNT(*)
            FROM copies c
            WHERE c.book_id=b.id
            AND c.status='available'
            AND COALESCE(c.lost,0)=0
        ) AS available

        FROM books b

        WHERE (?=1 OR b.active=1)

        AND (
            ?=''
            OR instr(lower(b.title),lower(?))>0
            OR instr(lower(b.author),lower(?))>0
            OR instr(lower(COALESCE(b.book_code,'')),lower(?))>0
        )

        ORDER BY b.id DESC
        """,
        (
            int(inactive),
            query,
            query,
            query,
            query
        )
    ).fetchall()

    return render_template(
        "catalogue.html",
        title="Book catalogue",
        books=books,
        query=query,
        include_inactive=inactive
    )


# =====================================================
# LIBRARIAN: ADD BOOK
# =====================================================

@app.route("/books/add", methods=["GET", "POST"])
@librarian_required
def add_book():

    if request.method == "POST":

        try:

            title = field("title")
            author = field("author")

            count = int(
                request.form.get("count", "1")
            )

            if count < 1 or count > 500:
                raise ValueError(
                    "Copy count must be between 1 and 500."
                )

            with db():

                cursor = db().execute(
                    """
                    INSERT INTO books(title,author,book_code)
                    VALUES(?,?,?)
                    """,
                    (
                        title,
                        author,
                        ""
                    )
                )

                book_id = cursor.lastrowid
                book_code = generate_book_code(book_id)

                db().execute(
                    "UPDATE books SET book_code=? WHERE id=?",
                    (book_code, book_id)
                )

                db().executemany(
                    """
                    INSERT INTO copies(book_id)
                    VALUES(?)
                    """,
                    [(book_id,)] * count
                )
                audit("Book added", "book", book_id,
                      f"{book_code}; {count} physical copies")

            flash(
                f"Book {book_code} registered with {count} copies."
            )

            return redirect(
                url_for("catalogue")
            )

        except ValueError as error:
            flash(str(error))

    return render_template(
        "add_book.html",
        title="Register a book"
    )


# =====================================================
# LIBRARIAN: BOOK DETAILS
# =====================================================

@app.route(
    "/books/<int:book_id>",
    methods=["GET", "POST"]
)
@librarian_required
def book_details(book_id):

    book = get_book(book_id)

    if request.method == "POST":

        try:

            title = field("title")
            author = field("author")

            with db():

                db().execute(
                    """
                    UPDATE books
                    SET title=?,author=?
                    WHERE id=?
                    """,
                    (
                        title,
                        author,
                        book_id
                    )
                )
                audit("Book edited", "book", book_id, "Title or author updated")

            flash("Book details updated.")

            return redirect(
                url_for("catalogue")
            )

        except ValueError as error:
            flash(str(error))

    copies = db().execute(
        """
        SELECT *
        FROM copies
        WHERE book_id=?
        ORDER BY id
        """,
        (book_id,)
    ).fetchall()

    return render_template(
        "book_details.html",
        title=f"Book B-{book_id}",
        book=book,
        copies=copies
    )


@app.post("/books/<int:book_id>/status")
@librarian_required
def book_status(book_id):

    get_book(book_id)

    active = request.form.get("active")

    if active not in ("0", "1"):
        abort(400)

    with db():
        db().execute(
            "UPDATE books SET active=? WHERE id=?",
            (int(active), book_id)
        )
        audit("Book status changed", "book", book_id, f"active={active}")

    flash("Book status updated.")

    return redirect(
        url_for("book_details", book_id=book_id)
    )


@app.post("/books/<int:book_id>/copies")
@librarian_required
def add_copies(book_id):

    book = get_book(book_id)

    try:
        count = int(request.form.get("count", "1"))
        if count < 1 or count > 100:
            raise ValueError("Copy count must be between 1 and 100.")
    except ValueError as error:
        flash(str(error))
        return redirect(url_for("book_details", book_id=book_id))

    if not book["active"]:
        flash("Inactive books cannot have copies added.")
        return redirect(url_for("book_details", book_id=book_id))

    with db():
        db().executemany(
            "INSERT INTO copies(book_id) VALUES(?)",
            [(book_id,)] * count
        )
        audit("Copies added", "book", book_id, f"count={count}")

    flash(f"{count} copy/copies added.")

    return redirect(
        url_for("book_details", book_id=book_id)
    )


@app.post("/books/<int:book_id>/delete")
@librarian_required
def book_delete(book_id):

    book = get_book(book_id)

    with db():
        audit("Book deleted", "book", book_id, book["book_code"] or "")
        db().execute(
            "DELETE FROM loans WHERE copy_id IN (SELECT id FROM copies WHERE book_id=?)",
            (book_id,)
        )
        db().execute(
            "DELETE FROM copies WHERE book_id=?",
            (book_id,)
        )
        db().execute(
            "DELETE FROM books WHERE id=?",
            (book_id,)
        )

    flash(f"Book {book['book_code'] or f'B-{book_id}'} removed.")

    return redirect(url_for("catalogue"))


@app.post("/books/<int:book_id>/copies/delete-selected")
@librarian_required
def delete_selected_copies(book_id):

    get_book(book_id)

    raw_ids = request.form.getlist("copy_ids")
    copy_ids = []

    for raw_id in raw_ids:
        try:
            copy_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if copy_id not in copy_ids:
            copy_ids.append(copy_id)

    if not copy_ids:
        flash("Select at least one physical copy to delete.")
        return redirect(url_for("book_details", book_id=book_id))

    placeholders = ",".join("?" for _ in copy_ids)
    params = [book_id] + copy_ids

    selected_copies = db().execute(
        f"""
        SELECT id, status
        FROM copies
        WHERE book_id=? AND id IN ({placeholders})
        """,
        params
    ).fetchall()

    if not selected_copies:
        flash("No matching physical copies were found.")
        return redirect(url_for("book_details", book_id=book_id))

    on_loan_ids = [
        copy["id"] for copy in selected_copies
        if copy["status"] == "on_loan"
    ]

    if on_loan_ids:
        flash("Copies that are currently on loan cannot be deleted.")
        return redirect(url_for("book_details", book_id=book_id))

    selected_placeholders = ",".join("?" for _ in selected_copies)
    selected_ids = [copy["id"] for copy in selected_copies]

    with db():
        audit("Copies deleted", "book", book_id,
              f"copy_ids={','.join(str(copy_id) for copy_id in selected_ids)}")
        db().execute(
            f"""
            DELETE FROM loans
            WHERE copy_id IN ({selected_placeholders})
            """,
            selected_ids
        )
        db().execute(
            f"""
            DELETE FROM copies
            WHERE id IN ({selected_placeholders})
            """,
            selected_ids
        )

    flash(f"{len(selected_copies)} physical copy/copies deleted.")

    return redirect(url_for("book_details", book_id=book_id))


# =====================================================
# LIBRARIAN: MEMBERS
# =====================================================

@app.route("/members", methods=["GET", "POST"])
@librarian_required
def members():

    if request.method == "POST":

        try:

            name = field("name")
            student_id = request.form.get("student_id", "").strip()
            if not student_id:
                raise ValueError("Student ID is required.")
            if len(student_id) > 64:
                raise ValueError("Student ID must be 64 characters or fewer.")

            active = request.form.get(
                "active", "1"
            )

            if active not in ("0", "1"):
                raise ValueError("Invalid member status.")

            with db():

                db().execute(
                    """
                    INSERT INTO members(name,student_id,active)
                    VALUES(?,?,?)
                    """,
                    (
                        name,
                        student_id,
                        int(active)
                    )
                )
                member_id = db().execute(
                    "SELECT id FROM members WHERE student_id=?",
                    (student_id,),
                ).fetchone()["id"]
                audit("Borrower registered", "member", member_id,
                      f"Student ID {student_id}")

            flash("Member registered.")

            return redirect(
                url_for("members")
            )

        except ValueError as error:
            flash(str(error))

    rows = db().execute(
        """
        SELECT m.*,

        (
            SELECT COUNT(*)
            FROM loans l
            WHERE l.member_id=m.id
            AND l.returned_at IS NULL
        ) AS pending_books

        FROM members m

        ORDER BY m.id DESC
        """
    ).fetchall()

    return render_template(
        "members.html",
        title="Library members",
        rows=rows
    )


# =====================================================
# LIBRARIAN: MEMBER STATUS
# =====================================================

@app.post("/members/<int:member_id>/status")
@librarian_required
def member_status(member_id):

    get_member(member_id)

    active = request.form.get("active")

    if active not in ("0", "1"):
        abort(400)

    with db():

        db().execute(
            """
            UPDATE members
            SET active=?
            WHERE id=?
            """,
            (
                int(active),
                member_id
            )
        )
        audit("Borrower status changed", "member", member_id,
              f"active={active}")

    flash("Member status updated.")

    return redirect(
        url_for("members")
    )


# =====================================================
# ADMIN: BORROWER CREDENTIALS
# =====================================================

@app.route(
    "/members/<int:member_id>/credentials",
    methods=["GET", "POST"]
)
@admin_required
def member_credentials(member_id):

    member = get_member(member_id)

    if request.method == "POST":

        password = request.form.get(
            "password", ""
        ).strip()

        if (
            len(password) != 8
            or not password.isdigit()
        ):

            flash(
                "Password must be exactly 8 digits (numbers only)."
            )

        else:

            try:

                with db():

                    db().execute(
                        """
                        UPDATE members
                        SET username=?, password_hash=?
                        WHERE id=?
                        """,
                        (
                            str(member_id),
                            generate_password_hash(password),
                            member_id
                        )
                    )
                    audit("Borrower credentials reset", "member", member_id,
                          "Member password changed")

                flash(
                    f"8-digit login code set for {member['name']}."
                )

                return redirect(
                    url_for("members")
                )

            except sqlite3.IntegrityError:

                flash("Error setting password.")

    return render_template(
        "member_credentials.html",
        title="Set Member Login",
        member=member
    )


# =====================================================
# LIBRARIAN: DELETE BORROWER
# =====================================================

@app.post("/members/<int:member_id>/delete")
@librarian_required
def member_delete(member_id):

    get_member(member_id)

    has_open_loans = db().execute(
        """
        SELECT COUNT(*)
        FROM loans
        WHERE member_id=?
        AND returned_at IS NULL
        """,
        (member_id,)
    ).fetchone()[0]

    if has_open_loans > 0:

        flash(
            "Cannot delete member. They still have books pending to return."
        )

        return redirect(
            url_for("members")
        )

    try:

        with db():
            audit("Borrower deleted", "member", member_id,
                  "Borrower and eligible loan history deleted")

            db().execute(
                "DELETE FROM loans WHERE member_id=?",
                (member_id,)
            )

            db().execute(
                "DELETE FROM members WHERE id=?",
                (member_id,)
            )

        flash("Member deleted successfully.")

    except sqlite3.IntegrityError:

        flash(
            "Error deleting member. They may be linked to other records."
        )

    return redirect(
        url_for("members")
    )


# =====================================================
# LIBRARIAN: LENDING AND RETURNS
# =====================================================

@app.get("/loans")
@librarian_required
def admin_loans():

    search_code = request.args.get("book_search", "").strip()

    loans = db().execute(
        """
        SELECT
            l.*,
            m.name AS member_name,
            b.title AS book_title,
            b.book_code AS book_code,
            c.id AS copy_id,
            b.book_code || '.' || c.copy_number AS copy_code,
            s.username AS staff_name,

            CAST(
                julianday('now') - julianday(l.due_at)
                AS INTEGER
            ) AS days_overdue

        FROM loans l

        JOIN members m
            ON l.member_id=m.id

        JOIN copies c
            ON l.copy_id=c.id

        JOIN books b
            ON c.book_id=b.id

        JOIN staff s
            ON l.issued_by=s.id

        ORDER BY l.returned_at ASC, l.id DESC
        """
    ).fetchall()

    processed_loans = []

    for loan in loans:
        fine = get_loan_outstanding_fine(dict(loan))
        loan_dict = dict(loan)
        loan_dict["fine"] = fine
        processed_loans.append(loan_dict)

    search_result = []
    if search_code:
        matches = db().execute(
            """
            SELECT
                l.*,
                m.name AS member_name,
                b.title AS book_title,
                b.book_code AS book_code,
                c.id AS copy_id,
                b.book_code || '.' || c.copy_number AS copy_code,
                s.username AS staff_name,
                CAST(julianday('now') - julianday(l.due_at) AS INTEGER) AS days_overdue
            FROM loans l
            JOIN members m ON l.member_id=m.id
            JOIN copies c ON l.copy_id=c.id
            JOIN books b ON c.book_id=b.id
            JOIN staff s ON l.issued_by=s.id
            WHERE lower(b.book_code || '.' || c.copy_number)=lower(?)
            ORDER BY l.returned_at ASC, l.id DESC
            """,
            (search_code,)
        ).fetchall()
        search_result = [dict(loan) for loan in matches]
        for loan in search_result:
            loan["fine"] = get_loan_outstanding_fine(loan)

    return render_template(
        "admin_loans.html",
        title="Lending",
        loans=processed_loans,
        search_code=search_code,
        search_result=search_result
    )


# =====================================================
# LIBRARIAN: ISSUE BOOK
# =====================================================

@app.post("/loans/issue")
@librarian_required
def issue_loan():

    copy_id = (request.form.get("copy_id") or "").strip()
    copy_code = (request.form.get("copy_code") or request.form.get("book_copy_id") or "").strip()
    student_id = (request.form.get("student_id") or "").strip()
    borrow_days = get_setting("borrow_days", 14)

    if copy_code:
        selected_copy = db().execute(
            """
            SELECT c.id, c.status, COALESCE(c.lost,0) AS lost, b.active
            FROM copies c JOIN books b ON b.id=c.book_id
            WHERE lower(b.book_code || '.' || c.copy_number)=lower(?)
            """,
            (copy_code,),
        ).fetchone()
    elif copy_id:
        selected_copy = db().execute(
            """
            SELECT c.id, c.status, COALESCE(c.lost,0) AS lost, b.active
            FROM copies c JOIN books b ON b.id=c.book_id
            WHERE c.id=?
            """,
            (copy_id,),
        ).fetchone()
    else:
        selected_copy = None

    if not selected_copy:
        flash("Book Copy ID was not found.")
        return redirect(url_for("admin_loans"))
    if selected_copy["status"] != "available" or selected_copy["active"] != 1 or selected_copy["lost"]:
        flash("This copy is unavailable or its book is inactive.")
        return redirect(url_for("admin_loans"))
    if not student_id:
        flash("Please enter the Student ID.")
        return redirect(url_for("admin_loans"))

    copy_id = selected_copy["id"]

    if borrow_days < 1 or borrow_days > 90:
        flash("Borrowing period must be between 1 and 90 days.")
        return redirect(url_for("admin_loans"))

    member = db().execute(
        """
        SELECT *
        FROM members
        WHERE student_id=? AND active=1
        """,
        (student_id,)
    ).fetchone()

    if member is None:
        flash("Student ID was not found or the borrower is inactive.")
        return redirect(url_for("admin_loans"))

    open_count = db().execute(
        "SELECT COUNT(*) FROM loans WHERE member_id=? AND returned_at IS NULL",
        (member["id"],),
    ).fetchone()[0]
    limit = get_setting("borrowing_limit", 5)
    if open_count >= limit:
        flash(f"Borrowing limit reached ({limit} books).")
        return redirect(url_for("admin_loans"))

    due_date = (
        datetime.now() + timedelta(days=borrow_days)
    ).strftime("%Y-%m-%d %H:%M:%S")

    try:
        with db():
            cursor = db().execute(
                """
                UPDATE copies
                SET status='on_loan'
                WHERE id=?
                AND status='available'
                """,
                (copy_id,)
            )
            if cursor.rowcount != 1:
                raise sqlite3.IntegrityError

            db().execute(
                """
                INSERT INTO loans (
                    copy_id,
                    member_id,
                    borrowed_at,
                    due_at,
                    issued_by,
                    fine_paid
                )
                VALUES (?,?,?,?,?,0)
                """,
                (
                    copy_id,
                    member["id"],
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    due_date,
                    session["staff_id"]
                )
            )
            audit("Book issued", "loan", copy_id,
                  f"Copy {copy_id} issued to member {member['id']}")

        flash(f"Book issued successfully to Student ID {student_id}.")

    except sqlite3.IntegrityError:
        flash("This copy is already issued to someone.")

    return redirect(url_for("admin_loans"))


# =====================================================
# RETURN BOOK
# =====================================================

@app.post("/loans/<int:loan_id>/return")
@librarian_required
def return_loan(loan_id):

    loan = db().execute(
        """
        SELECT *
        FROM loans
        WHERE id=?
        """,
        (loan_id,)
    ).fetchone()

    if not loan or loan["returned_at"] is not None:
        abort(404)

    try:

        with db():
            cursor = db().execute(
                """
                UPDATE loans
                SET returned_at=datetime('now'), returned_by=?
                WHERE id=?
                AND returned_at IS NULL
                """,
                (session["staff_id"], loan_id)
            )
            if cursor.rowcount != 1:
                raise sqlite3.IntegrityError

            cursor = db().execute(
                """
                UPDATE copies
                SET status='available'
                WHERE id=? AND status='on_loan'
                """,
                (loan["copy_id"],)
            )
            if cursor.rowcount != 1:
                raise sqlite3.IntegrityError
            audit("Book returned", "loan", loan_id,
                  f"Copy {loan['copy_id']} returned")

        flash("Book returned successfully.")

    except sqlite3.IntegrityError:

        flash("This loan was already returned or its copy status changed.")

    return redirect(url_for("admin_loans"))


@app.post("/loans/<int:loan_id>/fine-cleared")
@librarian_required
def clear_loan_fine(loan_id):

    loan = db().execute(
        "SELECT * FROM loans WHERE id=?",
        (loan_id,)
    ).fetchone()

    if not loan:
        abort(404)

    with db():
        db().execute(
            "UPDATE loans SET fine_paid=1 WHERE id=?",
            (loan_id,)
        )
        audit("Fine cleared", "loan", loan_id, "Outstanding fine marked paid")

    flash("Outstanding fine cleared.")
    return redirect(url_for("admin_loans"))


# =====================================================
# ROLE DASHBOARDS AND FAST LOOKUPS
# =====================================================

def dashboard_stats():
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    stats = {}
    stats["titles"] = db().execute("SELECT COUNT(*) FROM books").fetchone()[0]
    stats["copies"] = db().execute("SELECT COUNT(*) FROM copies").fetchone()[0]
    stats["available"] = db().execute(
        "SELECT COUNT(*) FROM copies WHERE status='available' AND COALESCE(lost,0)=0"
    ).fetchone()[0]
    stats["borrowed"] = db().execute(
        "SELECT COUNT(*) FROM loans WHERE returned_at IS NULL"
    ).fetchone()[0]
    stats["issued_total"] = db().execute(
        "SELECT COUNT(*) FROM loans"
    ).fetchone()[0]
    stats["overdue"] = db().execute(
        "SELECT COUNT(*) FROM loans WHERE returned_at IS NULL AND due_at < datetime('now')"
    ).fetchone()[0]
    stats["issued_today"] = db().execute(
        "SELECT COUNT(*) FROM loans WHERE substr(borrowed_at,1,10)=?",
        (today,),
    ).fetchone()[0]
    stats["returned_today"] = db().execute(
        "SELECT COUNT(*) FROM loans WHERE substr(returned_at,1,10)=?",
        (today,),
    ).fetchone()[0]

    unpaid_loans = db().execute(
        "SELECT * FROM loans WHERE returned_at IS NULL OR fine_paid=0"
    ).fetchall()
    stats["outstanding"] = sum(
        get_loan_outstanding_fine(dict(row)) for row in unpaid_loans
    )
    stats["members"] = db().execute("SELECT COUNT(*) FROM members").fetchone()[0]
    stats["active_members"] = db().execute(
        "SELECT COUNT(*) FROM members WHERE active=1"
    ).fetchone()[0]
    stats["librarians"] = db().execute(
        "SELECT COUNT(*) FROM staff WHERE role='librarian'"
    ).fetchone()[0]
    stats["active_librarians"] = db().execute(
        "SELECT COUNT(*) FROM staff WHERE role='librarian' AND active=1"
    ).fetchone()[0]
    stats["suspended_librarians"] = db().execute(
        "SELECT COUNT(*) FROM staff WHERE role='librarian' AND active=0"
    ).fetchone()[0]
    return stats


@app.get("/admin")
@app.get("/admin/")
@admin_required
def admin_dashboard():
    stats = dashboard_stats()
    librarian_activity = db().execute(
        """
        SELECT a.*, s.username AS actor_name
        FROM audit_logs a
        LEFT JOIN staff s ON s.id=a.actor_id
        WHERE a.actor_role='librarian'
        ORDER BY a.id DESC LIMIT 10
        """
    ).fetchall()
    security_events = db().execute(
        "SELECT * FROM security_events ORDER BY id DESC LIMIT 10"
    ).fetchall()
    return render_template(
        "admin_dashboard.html", title="Admin Dashboard",
        stats=stats, librarian_activity=librarian_activity,
        security_events=security_events
    )


@app.get("/librarian")
@app.get("/librarian/")
@librarian_required
def librarian_dashboard():
    stats = dashboard_stats()
    recent_issued = db().execute(
        """
        SELECT l.*, b.title, b.book_code || '.' || c.copy_number AS copy_code,
               m.name AS member_name, m.student_id
        FROM loans l JOIN copies c ON c.id=l.copy_id
        JOIN books b ON b.id=c.book_id JOIN members m ON m.id=l.member_id
        ORDER BY l.borrowed_at DESC LIMIT 8
        """
    ).fetchall()
    recent_returned = db().execute(
        """
        SELECT l.*, b.title, b.book_code || '.' || c.copy_number AS copy_code,
               m.name AS member_name, m.student_id
        FROM loans l JOIN copies c ON c.id=l.copy_id
        JOIN books b ON b.id=c.book_id JOIN members m ON m.id=l.member_id
        WHERE l.returned_at IS NOT NULL
        ORDER BY l.returned_at DESC LIMIT 8
        """
    ).fetchall()
    overdue = db().execute(
        """
        SELECT l.*, b.title, b.book_code || '.' || c.copy_number AS copy_code,
               m.name AS member_name, m.student_id
        FROM loans l JOIN copies c ON c.id=l.copy_id
        JOIN books b ON b.id=c.book_id JOIN members m ON m.id=l.member_id
        WHERE l.returned_at IS NULL AND l.due_at < datetime('now')
        ORDER BY l.due_at ASC LIMIT 10
        """
    ).fetchall()
    overdue = [dict(row) for row in overdue]
    for loan in overdue:
        loan["fine"] = get_loan_outstanding_fine(loan)
    return render_template(
        "librarian_dashboard.html", title="Librarian Dashboard",
        stats=stats, recent_issued=recent_issued,
        recent_returned=recent_returned, overdue=overdue
    )


@app.get("/api/copy/<path:copy_code>")
@librarian_required
def api_copy_lookup(copy_code):
    copy = db().execute(
        """
        SELECT c.id, c.status, c.copy_number,
               b.id AS book_id, b.title, b.author, b.active,
               b.book_code || '.' || c.copy_number AS copy_code
        FROM copies c JOIN books b ON b.id=c.book_id
        WHERE lower(b.book_code || '.' || c.copy_number)=lower(?)
        """,
        (copy_code.strip(),),
    ).fetchone()
    if not copy:
        return jsonify({"found": False}), 404
    result = dict(copy)
    return jsonify({"found": True, "copy": result})


@app.get("/api/student/<student_id>")
@librarian_required
def api_student_lookup(student_id):
    member = db().execute(
        "SELECT id, student_id, name, active FROM members WHERE student_id=?",
        (student_id.strip(),),
    ).fetchone()
    if not member:
        return jsonify({"found": False}), 404
    result = dict(member)
    result["borrowed_count"] = db().execute(
        "SELECT COUNT(*) FROM loans WHERE member_id=? AND returned_at IS NULL",
        (member["id"],),
    ).fetchone()[0]
    result["eligible"] = bool(member["active"]) and result["borrowed_count"] < get_setting("borrowing_limit", 5)
    return jsonify({"found": True, "student": result})


@app.get("/api/return/<path:copy_code>")
@librarian_required
def api_return_lookup(copy_code):
    loan = db().execute(
        """
        SELECT l.*, b.title, b.book_code || '.' || c.copy_number AS copy_code,
               m.name AS member_name, m.student_id
        FROM loans l JOIN copies c ON c.id=l.copy_id
        JOIN books b ON b.id=c.book_id JOIN members m ON m.id=l.member_id
        WHERE lower(b.book_code || '.' || c.copy_number)=lower(?)
        AND l.returned_at IS NULL
        """,
        (copy_code.strip(),),
    ).fetchone()
    if not loan:
        return jsonify({"found": False}), 404
    result = dict(loan)
    result["fine"] = get_loan_outstanding_fine(result)
    return jsonify({"found": True, "loan": result})


@app.route("/settings", methods=["GET", "POST"])
@admin_required
def library_settings():
    if request.method == "POST":
        bounds = {
            "borrow_days": (1, 90, int),
            "fine_per_day": (0, 100000, float),
            "borrowing_limit": (1, 100, int),
            "lost_book_fee": (0, 100000000, float),
        }
        updates = []
        for key, (minimum, maximum, parser) in bounds.items():
            raw = request.form.get(key)
            if raw is None:
                continue
            try:
                value = parser(raw)
            except (TypeError, ValueError):
                abort(400)
            if not math.isfinite(value) or value < minimum or value > maximum:
                abort(400)
            updates.append((key, str(value)))
        with db():
            for key, value in updates:
                db().execute(
                    "INSERT INTO settings(key,value) VALUES(?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, value),
                )
                audit("Administrative setting changed", "setting", key,
                      f"{key}={value}")
        flash("Library settings updated.")
        return redirect(url_for("library_settings"))
    values = {
        key: get_setting(key, default)
        for key, default in (
            ("borrow_days", 14),
            ("fine_per_day", 10),
            ("borrowing_limit", 5),
            ("lost_book_fee", 500),
        )
    }
    return render_template("settings.html", title="Library Settings", values=values)


@app.get("/audit")
@admin_required
def audit_log():
    rows = db().execute(
        "SELECT * FROM audit_logs ORDER BY id DESC LIMIT 500"
    ).fetchall()
    return render_template("audit.html", title="System Activity", rows=rows)


@app.get("/security-events")
@admin_required
def security_event_log():
    rows = db().execute(
        "SELECT * FROM security_events ORDER BY id DESC LIMIT 500"
    ).fetchall()
    return render_template(
        "security_events.html",
        title="Security Events",
        rows=rows,
    )


@app.get("/admin/backup")
@admin_required
def download_database_backup():
    descriptor, backup_path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(descriptor)
    try:
        destination = sqlite3.connect(backup_path)
        try:
            db().backup(destination)
        finally:
            destination.close()
        with open(backup_path, "rb") as backup_file:
            backup_data = backup_file.read()
        return send_file(
            io.BytesIO(backup_data),
            mimetype="application/vnd.sqlite3",
            as_attachment=True,
            download_name="olms-backup.sqlite3",
        )
    finally:
        if os.path.exists(backup_path):
            os.remove(backup_path)


@app.post("/staff/<int:staff_id>/status")
@admin_required
def staff_status(staff_id):
    staff = db().execute("SELECT * FROM staff WHERE id=?", (staff_id,)).fetchone()
    if not staff:
        abort(404)
    if staff["username"].lower() == "mustafa":
        flash("The primary Mustafa Admin account cannot be deactivated.")
        return redirect(url_for("register"))
    if staff["role"] != "librarian":
        flash("Only Librarian accounts can be suspended or reactivated here.")
        return redirect(url_for("register"))
    active = request.form.get("active")
    if active not in ("0", "1"):
        abort(400)
    with db():
        db().execute("UPDATE staff SET active=? WHERE id=?", (int(active), staff_id))
        audit("Librarian account status changed", "staff", staff_id,
              f"active={active}")
    flash("Staff account status updated.")
    return redirect(url_for("register"))


@app.post("/staff/<int:staff_id>/reset-password")
@admin_required
def reset_staff_password(staff_id):
    staff = db().execute(
        "SELECT id, username, role FROM staff WHERE id=?",
        (staff_id,),
    ).fetchone()
    if not staff:
        abort(404)
    if staff["role"] != "librarian":
        abort(403)
    password = request.form.get("password", "")
    if len(password) < 8:
        flash("Password must be at least 8 characters.")
        return redirect(url_for("register"))
    with db():
        db().execute(
            "UPDATE staff SET password_hash=? WHERE id=?",
            (generate_password_hash(password), staff_id),
        )
        audit("Librarian password reset", "staff", staff_id,
              "Password reset by an Admin")
    flash(f"Password reset for {staff['username']}.")
    return redirect(url_for("register"))


@app.post("/loans/<int:loan_id>/lost")
@librarian_required
def mark_lost(loan_id):
    loan = db().execute(
        "SELECT * FROM loans WHERE id=? AND returned_at IS NULL",
        (loan_id,),
    ).fetchone()
    if not loan:
        abort(404)
    fee = get_setting("lost_book_fee", 500)
    try:
        with db():
            cursor = db().execute(
                """
                UPDATE copies SET status='available', lost=1
                WHERE id=? AND status='on_loan' AND COALESCE(lost,0)=0
                """,
                (loan["copy_id"],),
            )
            if cursor.rowcount != 1:
                raise sqlite3.IntegrityError
            cursor = db().execute(
                """
                UPDATE loans
                SET returned_at=datetime('now'), returned_by=?, lost_at=datetime('now'),
                    lost_by=?, loss_fee=?, fine_paid=0
                WHERE id=? AND returned_at IS NULL
                """,
                (session["staff_id"], session["staff_id"], fee, loan_id),
            )
            if cursor.rowcount != 1:
                raise sqlite3.IntegrityError
            audit("Book marked lost", "loan", loan_id,
                  f"loss_fee={fee}")
        flash("Book marked lost. Loss fee has been recorded.")
    except sqlite3.IntegrityError:
        flash("This loan is no longer active or the copy status changed.")
    return redirect(url_for("admin_loans"))


# =====================================================
# MEMBER DASHBOARD
# =====================================================

@app.get("/member/")
@member_required
def member_dashboard():

    query = request.args.get(
        "q", ""
    ).strip()

    search_books = []

    if query:

        search_books = db().execute(
            """
            SELECT b.*,

            (
                SELECT COUNT(*)
                FROM copies c
                WHERE c.book_id=b.id
                AND c.status='available'
            ) AS available

            FROM books b

            WHERE b.active=1

            AND (
                instr(lower(b.title),lower(?))>0
                OR instr(lower(b.author),lower(?))>0
            )
            """,
            (
                query,
                query
            )
        ).fetchall()

    # Current loans
    open_loans = db().execute(
        """
        SELECT
            l.*,
            b.title,
            b.author,
            c.id AS copy_id,
            b.book_code || '.' || c.copy_number AS copy_code,

            CAST(
                julianday('now') - julianday(l.due_at)
                AS INTEGER
            ) AS days_overdue

        FROM loans l

        JOIN copies c
            ON l.copy_id=c.id

        JOIN books b
            ON c.book_id=b.id

        WHERE l.member_id=?
        AND l.returned_at IS NULL

        ORDER BY l.due_at ASC
        """,
        (session["member_id"],)
    ).fetchall()

    processed_open = []

    for loan in open_loans:
        loan_dict = dict(loan)
        loan_dict["fine"] = get_loan_outstanding_fine(loan_dict)

        processed_open.append(
            loan_dict
        )

    # Returned book history
    history = db().execute(
        """
        SELECT
            l.*,
            b.title,
            b.author,
            c.id AS copy_id,
            b.book_code || '.' || c.copy_number AS copy_code

        FROM loans l

        JOIN copies c
            ON l.copy_id=c.id

        JOIN books b
            ON c.book_id=b.id

        WHERE l.member_id=?
        AND l.returned_at IS NOT NULL

        ORDER BY l.returned_at DESC
        """,
        (session["member_id"],)
    ).fetchall()

    return render_template(
        "member_dashboard.html",
        title="My Dashboard",
        open_loans=processed_open,
        history=history,
        search_books=search_books,
        query=query
    )


# =====================================================
# APPLICATION START
# =====================================================

if __name__ == "__main__":

    with app.app_context():

        staff_count = db().execute(
            "SELECT COUNT(*) FROM staff"
        ).fetchone()[0]

        if not staff_count:

            raise SystemExit("No Admin account exists. Reinitialize the database.")

    print("Open http://127.0.0.1:5000 in your browser.")

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False
    )
