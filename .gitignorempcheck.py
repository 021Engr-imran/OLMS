from app import app, init_db
import os, tempfile

fd, path = tempfile.mkstemp(suffix='.sqlite3')
os.close(fd)
app.config['TESTING'] = True
app.config['DATABASE'] = path
app.config['SECRET_KEY'] = 'testing'

with app.app_context():
    init_db()
    from app import db
    db().execute('DELETE FROM books')
    db().execute('DELETE FROM copies')
    db().execute("INSERT INTO books(id,title,author,edition,book_code,active) VALUES(1,'Test Book','Author','1st','B-1',1)")
    db().execute("INSERT INTO copies(book_id,status) VALUES(1,'available')")
    db().commit()

client = app.test_client()
with client.session_transaction() as s:
    s['role'] = 'admin'
    s['staff_id'] = 1
    s['username'] = 'admin'

resp = client.get('/books/1')
html = resp.get_data(as_text=True)
print('status', resp.status_code)
print('contains_physical', 'Physical copies' in html)
print('contains_save', 'Save changes' in html)
print('contains_delete', 'Delete book' in html)
