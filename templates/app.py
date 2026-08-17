from flask import Flask, render_template, request, redirect, url_for, session, flash, send_from_directory, abort
from werkzeug.utils import secure_filename
from functools import wraps
import sqlite3, os, secrets

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", secrets.token_hex(32))
BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "books.db")
UPLOADS = os.path.join(BASE, "uploads")
os.makedirs(UPLOADS, exist_ok=True)

ALLOWED = {"pdf", "epub"}
IMAGE_ALLOWED = {"jpg", "jpeg", "png", "webp"}

def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    c = db()
    c.execute("""CREATE TABLE IF NOT EXISTS books(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        author TEXT NOT NULL,
        category TEXT NOT NULL,
        description TEXT NOT NULL,
        filename TEXT,
        cover TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'user',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS favorites(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        book_id INTEGER NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(user_id, book_id),
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(book_id) REFERENCES books(id) ON DELETE CASCADE
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS ratings(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        book_id INTEGER NOT NULL,
        rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(user_id, book_id),
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY(book_id) REFERENCES books(id) ON DELETE CASCADE
    )""")
    # Upgrade old v6 databases safely.
    cols = {r["name"] for r in c.execute("PRAGMA table_info(books)").fetchall()}
    if "cover" not in cols:
        c.execute("ALTER TABLE books ADD COLUMN cover TEXT")
    c.execute("CREATE INDEX IF NOT EXISTS idx_favorites_book ON favorites(book_id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_ratings_book ON ratings(book_id)")
    c.commit()
    c.close()

def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    c = db()
    u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    c.close()
    return u

def user_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("user_login", next=request.path))
        return fn(*args, **kwargs)
    return wrapped

def admin_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("admin"):
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapped

def save_upload(file_obj, allowed):
    if not file_obj or not file_obj.filename:
        return None
    original = secure_filename(file_obj.filename)
    if not original or "." not in original:
        return None
    ext = original.rsplit(".", 1)[-1].lower()
    if ext not in allowed:
        return None
    filename = f"{secrets.token_hex(8)}_{original}"
    file_obj.save(os.path.join(UPLOADS, filename))
    return filename

@app.route("/")
def home():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "همه").strip()
    c = db()
    base = """SELECT b.*, ROUND(COALESCE(AVG(r.rating),0),1) AS avg_rating,
              COUNT(DISTINCT r.id) AS rating_count, COUNT(DISTINCT f.id) AS favorite_count
              FROM books b LEFT JOIN ratings r ON r.book_id=b.id LEFT JOIN favorites f ON f.book_id=b.id"""
    where=[]; params=[]
    if q:
        where.append("(b.title LIKE ? OR b.author LIKE ? OR b.description LIKE ?)")
        params += [f"%{q}%",f"%{q}%",f"%{q}%"]
    if category != "همه":
        where.append("b.category=?"); params.append(category)
    sql=base + (" WHERE "+" AND ".join(where) if where else "") + " GROUP BY b.id ORDER BY b.id DESC"
    books=c.execute(sql,params).fetchall()
    categories=c.execute("SELECT category, COUNT(*) AS count FROM books GROUP BY category ORDER BY category").fetchall()
    total=c.execute("SELECT COUNT(*) FROM books").fetchone()[0]
    uid=session.get("user_id")
    fav_ids=set()
    if uid:
        fav_ids={r["book_id"] for r in c.execute("SELECT book_id FROM favorites WHERE user_id=?", (uid,)).fetchall()}
    c.close()
    return render_template("index.html", books=books, categories=categories, total=total, q=q,
                           active_category=category, fav_ids=fav_ids, user=current_user())

@app.route("/admin/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        expected = os.environ.get("ADMIN_PASSWORD", "ChangeMe123!")
        if username == "admin" and secrets.compare_digest(password, expected):
            session["admin"] = True
            return redirect(url_for("admin"))
        flash("نام کاربری یا رمز عبور نادرست است.", "error")
    return render_template("login.html")

@app.route("/admin/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))

@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        author = request.form.get("author", "").strip()
        category = request.form.get("category", "علم").strip()
        description = request.form.get("description", "").strip()
        if not title or not author or not description:
            flash("عنوان، نویسنده و توضیحات الزامی است.", "error")
            return redirect(url_for("admin"))

        f = request.files.get("file")
        cover_file = request.files.get("cover")
        filename = save_upload(f, ALLOWED)
        cover = save_upload(cover_file, IMAGE_ALLOWED)

        if f and f.filename and not filename:
            flash("فایل کتاب باید PDF یا EPUB باشد.", "error")
            return redirect(url_for("admin"))
        if cover_file and cover_file.filename and not cover:
            flash("جلد باید JPG، PNG یا WEBP باشد.", "error")
            return redirect(url_for("admin"))

        c = db()
        c.execute(
            "INSERT INTO books(title,author,category,description,filename,cover) VALUES(?,?,?,?,?,?)",
            (title, author, category, description, filename, cover)
        )
        c.commit()
        c.close()
        flash("کتاب با موفقیت اضافه شد.", "success")
        return redirect(url_for("admin"))

    c = db()
    books = c.execute("SELECT * FROM books ORDER BY id DESC").fetchall()
    stats = {
        "total": c.execute("SELECT COUNT(*) FROM books").fetchone()[0],
        "files": c.execute("SELECT COUNT(*) FROM books WHERE filename IS NOT NULL").fetchone()[0],
        "categories": c.execute("SELECT COUNT(DISTINCT category) FROM books").fetchone()[0],
        "users": c.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "ratings": c.execute("SELECT COUNT(*) FROM ratings").fetchone()[0],
        "favorites": c.execute("SELECT COUNT(*) FROM favorites").fetchone()[0],
    }
    c.close()
    return render_template("admin.html", books=books, stats=stats)

@app.route("/admin/edit/<int:book_id>", methods=["GET", "POST"])
@admin_required
def edit_book(book_id):
    c=db()
    b=c.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
    if not b:
        c.close(); abort(404)
    if request.method=="POST":
        title=request.form.get("title","").strip()
        author=request.form.get("author","").strip()
        category=request.form.get("category","").strip()
        description=request.form.get("description","").strip()
        if not title or not author or not description:
            flash("عنوان، نویسنده و توضیحات الزامی است.","error")
            c.close(); return redirect(url_for("edit_book",book_id=book_id))
        filename=b["filename"]; cover=b["cover"]
        nf=request.files.get("file"); nc=request.files.get("cover")
        if nf and nf.filename:
            new=save_upload(nf,ALLOWED)
            if not new:
                flash("فایل کتاب باید PDF یا EPUB باشد.","error"); c.close()
                return redirect(url_for("edit_book",book_id=book_id))
            if filename and os.path.isfile(os.path.join(UPLOADS,filename)): os.remove(os.path.join(UPLOADS,filename))
            filename=new
        if nc and nc.filename:
            new=save_upload(nc,IMAGE_ALLOWED)
            if not new:
                flash("جلد باید JPG، PNG یا WEBP باشد.","error"); c.close()
                return redirect(url_for("edit_book",book_id=book_id))
            if cover and os.path.isfile(os.path.join(UPLOADS,cover)): os.remove(os.path.join(UPLOADS,cover))
            cover=new
        c.execute("""UPDATE books SET title=?,author=?,category=?,description=?,filename=?,cover=? WHERE id=?""",
                  (title,author,category,description,filename,cover,book_id))
        c.commit(); c.close()
        flash("اطلاعات کتاب ویرایش شد.","success")
        return redirect(url_for("admin"))
    c.close()
    return render_template("edit_book.html", book=b)

@app.post("/admin/delete/<int:book_id>")
@admin_required
def delete(book_id):
    c = db()
    b = c.execute("SELECT filename, cover FROM books WHERE id=?", (book_id,)).fetchone()
    if not b:
        c.close()
        abort(404)
    for field in ("filename", "cover"):
        name = b[field]
        if name:
            path = os.path.join(UPLOADS, name)
            if os.path.isfile(path):
                os.remove(path)
    c.execute("DELETE FROM books WHERE id=?", (book_id,))
    c.commit()
    c.close()
    flash("کتاب حذف شد.", "success")
    return redirect(url_for("admin"))

@app.route("/download/<path:filename>")
def download(filename):
    return send_from_directory(UPLOADS, filename, as_attachment=False)

@app.route("/book/<int:book_id>")
def book(book_id):
    c = db()
    b = c.execute("""SELECT b.*, ROUND(COALESCE(AVG(r.rating),0),1) AS avg_rating,
                     COUNT(DISTINCT r.id) AS rating_count, COUNT(DISTINCT f.id) AS favorite_count
                     FROM books b LEFT JOIN ratings r ON r.book_id=b.id LEFT JOIN favorites f ON f.book_id=b.id
                     WHERE b.id=? GROUP BY b.id""", (book_id,)).fetchone()
    uid=session.get("user_id")
    my_rating=None; is_favorite=False
    if uid:
        rr=c.execute("SELECT rating FROM ratings WHERE user_id=? AND book_id=?", (uid,book_id)).fetchone()
        is_favorite=bool(c.execute("SELECT id FROM favorites WHERE user_id=? AND book_id=?", (uid,book_id)).fetchone())
        my_rating=rr["rating"] if rr else None
    c.close()
    if not b: abort(404)
    return render_template("book.html", book=b, user=current_user(), my_rating=my_rating, is_favorite=is_favorite)

if __name__ == "__main__":
    init_db()
    app.run(debug=False)
