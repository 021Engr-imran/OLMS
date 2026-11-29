# OLMS Getting Started

This file is a quick pointer to the current release documentation. See
[README.md](./README.md) for setup, role permissions, database backup, fine
testing, lost-book handling, security notes, and test commands.

## Windows quick start

From the folder containing `app.py`:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open `http://127.0.0.1:5000`. The initial Admin login is documented in
`README.md`; change its initial password after the first login.

## Roles

- **Admin:** Manages staff accounts, system settings, security/audit events,
  reports, and database backups.
- **Librarian:** Manages books and borrowers, and issues/returns books.
- **Student/Borrower:** Searches the catalogue and views only their own loans
  and borrowing history.

Run the tests with:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
