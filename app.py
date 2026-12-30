# -*- coding: utf-8 -*-
"""
سیستم مدیریت دانشجویان  (Python + Flask + MySQL)

اجرا (در GitHub Codespaces):  python app.py
برنامه خودش کتابخانه‌ها و MySQL را آماده می‌کند.
ورود:  admin / 1234

کد SQL (برنامه خودش این دستورها را اجرا می‌کند و اجرای دستی لازم نیست):

    CREATE DATABASE IF NOT EXISTS student_db CHARACTER SET utf8mb4;
    USE student_db;
    CREATE TABLE IF NOT EXISTS students (
        id             INT AUTO_INCREMENT PRIMARY KEY,
        first_name     VARCHAR(50)  NOT NULL,
        last_name      VARCHAR(50)  NOT NULL,
        student_number VARCHAR(20)  NOT NULL UNIQUE,
        major          VARCHAR(100) NOT NULL,
        term           INT          NOT NULL,
        gpa            DECIMAL(4,2) NOT NULL
    ) CHARACTER SET utf8mb4;
"""

import os
import secrets
import shutil
import socket
import subprocess
import sys
import time

# ---------------- آماده‌سازی خودکار ----------------
# اگر کتابخانه‌ها نصب نباشند، برنامه خودش آن‌ها را نصب می‌کند.
try:
    import flask
    import mysql.connector
except ImportError:
    print("در حال نصب کتابخانه‌ها ...")
    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", "flask", "mysql-connector-python"])

import mysql.connector
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from jinja2 import DictLoader

# ---------------- تنظیمات ----------------
# برای MySQL آنلاینِ دیگر، این مقادیر را با متغیر محیطی یا همین‌جا تغییر دهید.
DB_CONFIG = {
    "host": os.getenv("DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", "root123"),
}
DB_NAME = os.getenv("DB_NAME", "student_db")
ADMIN_USER = os.getenv("ADMIN_USER", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "1234")

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)


# ---------------- پایگاه داده ----------------
def query(sql, params=(), fetch=False):
    """یک دستور SQL را اجرا می‌کند و در صورت نیاز نتیجه را برمی‌گرداند."""
    conn = mysql.connector.connect(database=DB_NAME, charset="utf8mb4", **DB_CONFIG)
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, params)
        if fetch:
            return cur.fetchall()
        conn.commit()
    finally:
        conn.close()


def start_mysql():
    """اگر MySQL روشن نیست، آن را با Docker (موجود در Codespaces) راه می‌اندازد."""
    if os.getenv("DB_HOST"):
        return  # از MySQL آنلاین جداگانه استفاده می‌شود
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", DB_CONFIG["port"])) == 0:
            return  # از قبل روشن است
    if not shutil.which("docker"):
        raise SystemExit("MySQL پیدا نشد. برنامه را در GitHub Codespaces اجرا کنید.")
    print("در حال روشن کردن MySQL (بار اول ممکن است چند دقیقه طول بکشد) ...")
    if subprocess.run(["docker", "start", "mysqldb"], capture_output=True).returncode != 0:
        subprocess.check_call([
            "docker", "run", "-d", "--name", "mysqldb",
            "-e", f"MYSQL_ROOT_PASSWORD={DB_CONFIG['password']}",
            "-p", f"127.0.0.1:{DB_CONFIG['port']}:3306", "mysql:8"])


def init_db():
    """پایگاه داده و جدول را می‌سازد (تا آماده شدن MySQL چند بار تلاش می‌کند)."""
    for attempt in range(90):
        try:
            conn = mysql.connector.connect(**DB_CONFIG)
            break
        except mysql.connector.Error as err:
            if attempt == 89:
                raise SystemExit(f"اتصال به MySQL برقرار نشد: {err}")
            print("در انتظار آماده شدن MySQL ...")
            time.sleep(2)
    cur = conn.cursor()
    cur.execute(f"CREATE DATABASE IF NOT EXISTS `{DB_NAME}` CHARACTER SET utf8mb4")
    conn.close()
    query("""
        CREATE TABLE IF NOT EXISTS students (
            id             INT AUTO_INCREMENT PRIMARY KEY,
            first_name     VARCHAR(50)  NOT NULL,
            last_name      VARCHAR(50)  NOT NULL,
            student_number VARCHAR(20)  NOT NULL UNIQUE,
            major          VARCHAR(100) NOT NULL,
            term           INT          NOT NULL,
            gpa            DECIMAL(4,2) NOT NULL
        ) CHARACTER SET utf8mb4
    """)


# ---------------- توابع کمکی ----------------
def normalize(text):
    """ارقام فارسی/عربی را انگلیسی و حروف «ي» و «ك» عربی را فارسی می‌کند."""
    table = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك٫", "01234567890123456789یک.")
    return text.translate(table).strip()


def read_form():
    """اطلاعات فرم را می‌خواند و بررسی می‌کند. خروجی: (داده‌ها، خطا)"""
    fields = ["first_name", "last_name", "student_number", "major", "term", "gpa"]
    data = {f: normalize(request.form.get(f, "")) for f in fields}
    if not all(data.values()):
        return data, "همه فیلدها را پر کنید."
    if len(data["first_name"]) > 50 or len(data["last_name"]) > 50 or len(data["major"]) > 100:
        return data, "متن واردشده بیش از حد طولانی است."
    if not (data["student_number"].isdecimal() and len(data["student_number"]) <= 20):
        return data, "شماره دانشجویی باید فقط عدد (حداکثر ۲۰ رقم) باشد."
    try:
        term, gpa = int(data["term"]), float(data["gpa"])
    except ValueError:
        return data, "ترم و معدل باید عدد باشند."
    if not 1 <= term <= 20:
        return data, "ترم باید بین ۱ تا ۲۰ باشد."
    if not 0 <= gpa <= 20:
        return data, "معدل باید بین ۰ تا ۲۰ باشد."
    data["term"], data["gpa"] = term, round(gpa, 2)
    return data, None


def get_student(student_id):
    rows = query("SELECT * FROM students WHERE id = %s", (student_id,), fetch=True)
    if not rows:
        abort(404)
    return rows[0]


@app.before_request
def protect():
    # توکن امنیتی برای فرم‌ها (جلوگیری از CSRF)
    if "token" not in session:
        session["token"] = secrets.token_hex(16)
    if request.method == "POST" and request.form.get("token") != session["token"]:
        abort(400)
    # فقط مدیرِ واردشده به صفحه‌ها دسترسی دارد
    if request.endpoint not in ("login", "static") and not session.get("admin"):
        return redirect(url_for("login"))


# ---------------- ظاهر سایت (HTML و CSS) ----------------
CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:Vazirmatn,Tahoma,sans-serif;background:#eef4fd;color:#1e2a3a;line-height:1.9}
header{background:linear-gradient(90deg,#1565c0,#1e88e5);color:#fff;padding:14px 24px;
  display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px}
header h1{font-size:20px}
main{max-width:1000px;margin:24px auto;padding:0 14px}
.card{background:#fff;border-radius:14px;padding:22px;box-shadow:0 4px 18px rgba(21,101,192,.10);margin-bottom:20px}
.card h2{color:#1565c0;font-size:18px;margin-bottom:14px}
.stat{display:flex;justify-content:space-between;align-items:center;border-right:6px solid #1e88e5}
.stat b{font-size:38px;color:#1565c0}
input{width:100%;padding:9px 12px;border:1px solid #c5d8f0;border-radius:8px;font:inherit}
input:focus{outline:2px solid #90caf9;border-color:#1e88e5}
label{display:block;font-size:14px;margin-bottom:4px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;margin-bottom:18px}
.btn{display:inline-block;background:#1976d2;color:#fff;border:0;border-radius:8px;padding:8px 18px;
  font:inherit;cursor:pointer;text-decoration:none;white-space:nowrap}
.btn:hover{filter:brightness(1.1)}
.btn.light{background:#fff;color:#1565c0;border:1px solid #90caf9}
.btn.danger{background:#e53935}
.btn.small{padding:3px 12px;font-size:13px}
.search{display:flex;gap:8px;margin-bottom:14px}
.table-box{overflow-x:auto}
table{width:100%;border-collapse:collapse;text-align:center;font-size:14px}
th{background:#1976d2;color:#fff;padding:10px}
td{padding:9px;border-bottom:1px solid #e3eefb}
tr:nth-child(even) td{background:#f5f9ff}
.actions{display:flex;gap:6px;justify-content:center}
.msg{padding:10px 16px;border-radius:8px;margin-bottom:14px}
.msg.success{background:#e8f5e9;color:#2e7d32}
.msg.error{background:#ffebee;color:#c62828}
.login{max-width:380px;margin:60px auto}
.login h2{text-align:center}
.login label{margin-top:12px}
.login .btn{width:100%;margin-top:20px}
"""

BASE = """<!doctype html>
<html lang="fa" dir="rtl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>سیستم مدیریت دانشجویان</title>
  <style>{{ css|safe }}</style>
</head>
<body>
  <header>
    <h1>🎓 سیستم مدیریت دانشجویان</h1>
    {% if session.admin %}
    <form method="post" action="{{ url_for('logout') }}">
      <input type="hidden" name="token" value="{{ session.token }}">
      <button class="btn light">خروج از حساب</button>
    </form>
    {% endif %}
  </header>
  <main>
    {% for category, message in get_flashed_messages(with_categories=true) %}
      <div class="msg {{ category }}">{{ message }}</div>
    {% endfor %}
    {% block content %}{% endblock %}
  </main>
</body>
</html>"""

LOGIN = """{% extends "base.html" %}{% block content %}
<div class="card login">
  <h2>ورود مدیر</h2>
  <form method="post">
    <input type="hidden" name="token" value="{{ session.token }}">
    <label>نام کاربری</label><input name="username" required autofocus>
    <label>رمز عبور</label><input name="password" type="password" required>
    <button class="btn">ورود</button>
  </form>
</div>
{% endblock %}"""

PANEL = """{% extends "base.html" %}{% block content %}
<div class="card stat">
  <div><h2>پنل مدیریت</h2><a class="btn" href="{{ url_for('add') }}">➕ ثبت دانشجوی جدید</a></div>
  <div>تعداد کل دانشجویان: <b>{{ total }}</b></div>
</div>
<div class="card">
  <h2>لیست دانشجویان</h2>
  <form class="search" method="get">
    <input name="q" value="{{ q }}" placeholder="جستجو بر اساس نام یا شماره دانشجویی">
    <button class="btn">جستجو</button>
    {% if q %}<a class="btn light" href="{{ url_for('panel') }}">نمایش همه</a>{% endif %}
  </form>
  <div class="table-box">
    <table>
      <tr><th>ردیف</th><th>نام</th><th>نام خانوادگی</th><th>شماره دانشجویی</th>
          <th>رشته</th><th>ترم</th><th>معدل</th><th>عملیات</th></tr>
      {% for s in students %}
      <tr>
        <td>{{ loop.index }}</td><td>{{ s.first_name }}</td><td>{{ s.last_name }}</td>
        <td>{{ s.student_number }}</td><td>{{ s.major }}</td><td>{{ s.term }}</td><td>{{ s.gpa }}</td>
        <td>
          <div class="actions">
            <a class="btn small" href="{{ url_for('edit', student_id=s.id) }}">ویرایش</a>
            <form method="post" action="{{ url_for('delete', student_id=s.id) }}"
                  onsubmit="return confirm('این دانشجو حذف شود؟')">
              <input type="hidden" name="token" value="{{ session.token }}">
              <button class="btn small danger">حذف</button>
            </form>
          </div>
        </td>
      </tr>
      {% else %}
      <tr><td colspan="8">دانشجویی یافت نشد.</td></tr>
      {% endfor %}
    </table>
  </div>
</div>
{% endblock %}"""

FORM = """{% extends "base.html" %}{% block content %}
<div class="card">
  <h2>{{ title }}</h2>
  <form method="post">
    <input type="hidden" name="token" value="{{ session.token }}">
    <div class="grid">
      <div><label>نام</label><input name="first_name" maxlength="50" value="{{ s.first_name }}" required></div>
      <div><label>نام خانوادگی</label><input name="last_name" maxlength="50" value="{{ s.last_name }}" required></div>
      <div><label>شماره دانشجویی</label><input name="student_number" maxlength="20" inputmode="numeric" value="{{ s.student_number }}" required></div>
      <div><label>رشته</label><input name="major" maxlength="100" value="{{ s.major }}" required></div>
      <div><label>ترم</label><input name="term" inputmode="numeric" value="{{ s.term }}" required></div>
      <div><label>معدل (۰ تا ۲۰)</label><input name="gpa" inputmode="decimal" value="{{ s.gpa }}" required></div>
    </div>
    <button class="btn">ذخیره</button>
    <a class="btn light" href="{{ url_for('panel') }}">انصراف</a>
  </form>
</div>
{% endblock %}"""

app.jinja_loader = DictLoader(
    {"base.html": BASE, "login.html": LOGIN, "panel.html": PANEL, "form.html": FORM}
)
app.jinja_env.globals["css"] = CSS


# ---------------- صفحه‌ها ----------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = normalize(request.form.get("username", ""))
        password = normalize(request.form.get("password", ""))
        if username == ADMIN_USER and password == ADMIN_PASSWORD:
            session["admin"] = True
            return redirect(url_for("panel"))
        flash("نام کاربری یا رمز عبور اشتباه است.", "error")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
def panel():
    q = normalize(request.args.get("q", ""))
    if q:
        like = f"%{q}%"
        students = query(
            """SELECT * FROM students
               WHERE first_name LIKE %s OR last_name LIKE %s
                  OR CONCAT(first_name, ' ', last_name) LIKE %s
                  OR student_number LIKE %s
               ORDER BY id DESC""",
            (like, like, like, like), fetch=True)
    else:
        students = query("SELECT * FROM students ORDER BY id DESC", fetch=True)
    total = query("SELECT COUNT(*) AS n FROM students", fetch=True)[0]["n"]
    return render_template("panel.html", students=students, total=total, q=q)


@app.route("/add", methods=["GET", "POST"])
def add():
    data = {}
    if request.method == "POST":
        data, error = read_form()
        if error:
            flash(error, "error")
        else:
            try:
                query("""INSERT INTO students
                         (first_name, last_name, student_number, major, term, gpa)
                         VALUES (%s, %s, %s, %s, %s, %s)""", tuple(data.values()))
                flash("دانشجو با موفقیت ثبت شد.", "success")
                return redirect(url_for("panel"))
            except mysql.connector.IntegrityError:
                flash("این شماره دانشجویی قبلاً ثبت شده است.", "error")
    return render_template("form.html", title="ثبت دانشجوی جدید", s=data)


@app.route("/edit/<int:student_id>", methods=["GET", "POST"])
def edit(student_id):
    data = get_student(student_id)
    if request.method == "POST":
        data, error = read_form()
        if error:
            flash(error, "error")
        else:
            try:
                query("""UPDATE students SET first_name=%s, last_name=%s, student_number=%s,
                         major=%s, term=%s, gpa=%s WHERE id=%s""",
                      (*data.values(), student_id))
                flash("اطلاعات دانشجو ویرایش شد.", "success")
                return redirect(url_for("panel"))
            except mysql.connector.IntegrityError:
                flash("این شماره دانشجویی قبلاً ثبت شده است.", "error")
    return render_template("form.html", title="ویرایش اطلاعات دانشجو", s=data)


@app.route("/delete/<int:student_id>", methods=["POST"])
def delete(student_id):
    query("DELETE FROM students WHERE id = %s", (student_id,))
    flash("دانشجو حذف شد.", "success")
    return redirect(url_for("panel"))


if __name__ == "__main__":
    start_mysql()
    init_db()
    app.run(host="0.0.0.0", port=5000)
