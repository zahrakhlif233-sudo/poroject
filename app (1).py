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
    CREATE TABLE IF NOT EXISTS admins (
        username      VARCHAR(50)  PRIMARY KEY,
        password_hash VARCHAR(255) NOT NULL
    ) CHARACTER SET utf8mb4;
"""

import csv
import io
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
from flask import (Flask, Response, abort, flash, redirect, render_template, request,
                   session, url_for)
from jinja2 import DictLoader
from werkzeug.security import check_password_hash, generate_password_hash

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
    query("""
        CREATE TABLE IF NOT EXISTS admins (
            username      VARCHAR(50)  PRIMARY KEY,
            password_hash VARCHAR(255) NOT NULL
        ) CHARACTER SET utf8mb4
    """)
    # مدیر پیش‌فرض فقط بار اول ساخته می‌شود (رمز به‌صورت هش ذخیره می‌شود)
    query("INSERT IGNORE INTO admins (username, password_hash) VALUES (%s, %s)",
          (ADMIN_USER, generate_password_hash(ADMIN_PASSWORD)))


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


SORTS = {  # فقط همین ترتیب‌ها مجازند (امنیت در برابر SQL Injection)
    "new": ("جدیدترین", "id DESC"),
    "name": ("نام خانوادگی", "last_name, first_name"),
    "gpa": ("بیشترین معدل", "gpa DESC"),
    "term": ("ترم", "term, last_name"),
}


def search_students():
    """لیست دانشجویان بر اساس جستجو، رشته و ترتیب انتخاب‌شده."""
    q = normalize(request.args.get("q", ""))
    major = request.args.get("major", "")
    sort = request.args.get("sort", "new")
    if sort not in SORTS:
        sort = "new"
    where, params = [], []
    if q:
        like = f"%{q}%"
        where.append("""(first_name LIKE %s OR last_name LIKE %s
                         OR CONCAT(first_name, ' ', last_name) LIKE %s
                         OR student_number LIKE %s)""")
        params += [like] * 4
    if major:
        where.append("major = %s")
        params.append(major)
    sql = "SELECT * FROM students"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY " + SORTS[sort][1]
    return query(sql, tuple(params), fetch=True), q, major, sort


def major_report():
    return query("""SELECT major, COUNT(*) AS n, AVG(gpa) AS average, MAX(gpa) AS best
                    FROM students GROUP BY major ORDER BY n DESC, major""", fetch=True)


def status_of(gpa):
    if gpa >= 17:
        return "ممتاز", "good"
    if gpa < 12:
        return "مشروط", "bad"
    return "عادی", "normal"


app.jinja_env.globals["status_of"] = status_of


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
nav{background:#fff;box-shadow:0 2px 8px rgba(21,101,192,.08);display:flex;gap:6px;
  padding:8px 24px;flex-wrap:wrap}
nav a{color:#1565c0;text-decoration:none;padding:4px 14px;border-radius:8px}
nav a:hover,nav a.on{background:#e3f0ff}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px;margin-bottom:20px}
.stats .card{margin:0;text-align:center;border-top:5px solid #1e88e5}
.stats b{display:block;font-size:30px;color:#1565c0}
select{padding:9px 12px;border:1px solid #c5d8f0;border-radius:8px;font:inherit;background:#fff}
.search{flex-wrap:wrap}
.search input{flex:1;min-width:200px}
.badge{padding:2px 12px;border-radius:20px;font-size:12px}
.badge.good{background:#e8f5e9;color:#2e7d32}
.badge.normal{background:#e3f0ff;color:#1565c0}
.badge.bad{background:#ffebee;color:#c62828}
.toolbar{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}
.bar{background:#e3eefb;border-radius:6px;height:12px;min-width:120px}
.bar div{background:#1e88e5;height:12px;border-radius:6px}
footer{text-align:center;color:#7a8aa0;font-size:13px;padding:20px}
@media print{
  header,nav,footer,.stats,.search,.toolbar,.msg,.actions,.no-print{display:none!important}
  body{background:#fff}.card{box-shadow:none;padding:0}
  th{color:#000;background:#eee}
}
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
  {% if session.admin %}
  <nav>
    {% for endpoint, label in [('panel','🏠 پنل مدیریت'), ('add','➕ ثبت دانشجو'), ('report','📊 گزارش رشته‌ها'),
                               ('password','🔑 تغییر رمز'), ('about','ℹ️ درباره سامانه')] %}
    <a href="{{ url_for(endpoint) }}" class="{{ 'on' if request.endpoint == endpoint }}">{{ label }}</a>
    {% endfor %}
  </nav>
  {% endif %}
  <main>
    {% for category, message in get_flashed_messages(with_categories=true) %}
      <div class="msg {{ category }}">{{ message }}</div>
    {% endfor %}
    {% block content %}{% endblock %}
  </main>
  <footer>سیستم مدیریت دانشجویان — پروژه دانشگاهی با Python، Flask و MySQL</footer>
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
<div class="stats">
  <div class="card">تعداد کل دانشجویان<b>{{ stats.total }}</b></div>
  <div class="card">میانگین معدل<b>{{ "%.2f"|format(stats.average or 0) }}</b></div>
  <div class="card">بالاترین معدل<b>{{ "%.2f"|format(stats.best or 0) }}</b></div>
  <div class="card">تعداد رشته‌ها<b>{{ stats.majors }}</b></div>
</div>
<div class="card">
  <h2>لیست دانشجویان</h2>
  <form class="search" method="get">
    <input name="q" value="{{ q }}" placeholder="جستجو بر اساس نام یا شماره دانشجویی">
    <select name="major">
      <option value="">همه رشته‌ها</option>
      {% for m in majors %}<option value="{{ m.major }}" {{ 'selected' if m.major == major }}>{{ m.major }}</option>{% endfor %}
    </select>
    <select name="sort">
      {% for key, item in sorts.items() %}<option value="{{ key }}" {{ 'selected' if key == sort }}>{{ item[0] }}</option>{% endfor %}
    </select>
    <button class="btn">جستجو</button>
    <a class="btn light" href="{{ url_for('panel') }}">نمایش همه</a>
  </form>
  <div class="toolbar">
    <a class="btn" href="{{ url_for('add') }}">➕ ثبت دانشجو</a>
    <a class="btn light" href="{{ url_for('export', q=q, major=major, sort=sort) }}">📥 خروجی اکسل</a>
    <button type="button" class="btn light" onclick="window.print()">🖨️ چاپ لیست</button>
  </div>
  <div class="table-box">
    <table>
      <tr><th>ردیف</th><th>نام</th><th>نام خانوادگی</th><th>شماره دانشجویی</th><th>رشته</th>
          <th>ترم</th><th>معدل</th><th>وضعیت</th><th class="no-print">عملیات</th></tr>
      {% for s in students %}
      {% set label, color = status_of(s.gpa) %}
      <tr>
        <td>{{ loop.index }}</td><td>{{ s.first_name }}</td><td>{{ s.last_name }}</td>
        <td>{{ s.student_number }}</td><td>{{ s.major }}</td><td>{{ s.term }}</td>
        <td>{{ "%.2f"|format(s.gpa) }}</td><td><span class="badge {{ color }}">{{ label }}</span></td>
        <td class="no-print">
          <div class="actions">
            <a class="btn small light" href="{{ url_for('detail', student_id=s.id) }}">مشاهده</a>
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
      <tr><td colspan="9">دانشجویی یافت نشد.</td></tr>
      {% endfor %}
    </table>
  </div>
</div>
{% endblock %}"""

DETAIL = """{% extends "base.html" %}{% block content %}
{% set label, color = status_of(s.gpa) %}
<div class="card">
  <h2>پرونده دانشجو: {{ s.first_name }} {{ s.last_name }}</h2>
  <table>
    {% for title, value in [('نام', s.first_name), ('نام خانوادگی', s.last_name),
        ('شماره دانشجویی', s.student_number), ('رشته', s.major), ('ترم', s.term),
        ('معدل', "%.2f"|format(s.gpa)), ('وضعیت تحصیلی', label)] %}
    <tr><th>{{ title }}</th><td>{{ value }}</td></tr>
    {% endfor %}
  </table>
  <div class="toolbar no-print" style="margin-top:16px">
    <a class="btn" href="{{ url_for('edit', student_id=s.id) }}">ویرایش</a>
    <button type="button" class="btn light" onclick="window.print()">🖨️ چاپ</button>
    <a class="btn light" href="{{ url_for('panel') }}">بازگشت</a>
  </div>
</div>
{% endblock %}"""

REPORT = """{% extends "base.html" %}{% block content %}
<div class="card">
  <h2>گزارش رشته‌ها</h2>
  <div class="table-box">
    <table>
      <tr><th>رشته</th><th>تعداد دانشجو</th><th>نمودار</th><th>میانگین معدل</th><th>بالاترین معدل</th></tr>
      {% for r in rows %}
      <tr><td>{{ r.major }}</td><td>{{ r.n }}</td>
        <td><div class="bar"><div style="width:{{ r.n * 100 // rows[0].n }}%"></div></div></td>
        <td>{{ "%.2f"|format(r.average) }}</td><td>{{ "%.2f"|format(r.best) }}</td></tr>
      {% else %}
      <tr><td colspan="5">هنوز دانشجویی ثبت نشده است.</td></tr>
      {% endfor %}
    </table>
  </div>
</div>
{% endblock %}"""

PASSWORD = """{% extends "base.html" %}{% block content %}
<div class="card login">
  <h2>تغییر رمز عبور</h2>
  <form method="post">
    <input type="hidden" name="token" value="{{ session.token }}">
    <label>رمز فعلی</label><input name="old" type="password" required>
    <label>رمز جدید (حداقل ۴ نویسه)</label><input name="new" type="password" required>
    <label>تکرار رمز جدید</label><input name="again" type="password" required>
    <button class="btn">ذخیره</button>
  </form>
</div>
{% endblock %}"""

ABOUT = """{% extends "base.html" %}{% block content %}
<div class="card">
  <h2>درباره سامانه</h2>
  <p>این سامانه برای مدیریت اطلاعات دانشجویان طراحی شده است.</p>
  <p><b>ابزارها:</b> Python، Flask، MySQL، HTML و CSS</p>
  <p><b>امکانات:</b> ورود مدیر، ثبت، ویرایش، حذف و مشاهده دانشجو، جستجو، فیلتر و مرتب‌سازی،
     آمار و گزارش رشته‌ها، خروجی اکسل، چاپ و تغییر رمز عبور.</p>
  <p><b>وضعیت تحصیلی:</b> معدل ۱۷ و بالاتر «ممتاز»، کمتر از ۱۲ «مشروط» و بقیه «عادی».</p>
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
    {"base.html": BASE, "login.html": LOGIN, "panel.html": PANEL, "form.html": FORM,
     "detail.html": DETAIL, "report.html": REPORT, "password.html": PASSWORD,
     "about.html": ABOUT}
)
app.jinja_env.globals["css"] = CSS


# ---------------- صفحه‌ها ----------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = normalize(request.form.get("username", ""))
        password = normalize(request.form.get("password", ""))
        rows = query("SELECT * FROM admins WHERE username = %s", (username,), fetch=True)
        if rows and check_password_hash(rows[0]["password_hash"], password):
            session["admin"] = rows[0]["username"]
            return redirect(url_for("panel"))
        flash("نام کاربری یا رمز عبور اشتباه است.", "error")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
def panel():
    students, q, major, sort = search_students()
    stats = query("""SELECT COUNT(*) AS total, AVG(gpa) AS average, MAX(gpa) AS best,
                     COUNT(DISTINCT major) AS majors FROM students""", fetch=True)[0]
    return render_template("panel.html", students=students, stats=stats, majors=major_report(),
                           q=q, major=major, sort=sort, sorts=SORTS)


@app.route("/student/<int:student_id>")
def detail(student_id):
    return render_template("detail.html", s=get_student(student_id))


@app.route("/report")
def report():
    return render_template("report.html", rows=major_report())


@app.route("/export")
def export():
    def safe(value):  # جلوگیری از اجرای فرمول در اکسل
        text = str(value)
        return "'" + text if text.startswith(("=", "+", "-", "@")) else text

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["نام", "نام خانوادگی", "شماره دانشجویی", "رشته", "ترم", "معدل", "وضعیت"])
    for s in search_students()[0]:
        writer.writerow([safe(s["first_name"]), safe(s["last_name"]), s["student_number"],
                         safe(s["major"]), s["term"], s["gpa"], status_of(s["gpa"])[0]])
    # نشانه BOM باعث می‌شود اکسل متن فارسی را درست نمایش دهد
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=students.csv"})


@app.route("/password", methods=["GET", "POST"])
def password():
    if request.method == "POST":
        old, new, again = (normalize(request.form.get(f, "")) for f in ("old", "new", "again"))
        user = session["admin"]
        row = query("SELECT * FROM admins WHERE username = %s", (user,), fetch=True)[0]
        if not check_password_hash(row["password_hash"], old):
            flash("رمز فعلی اشتباه است.", "error")
        elif len(new) < 4 or new != again:
            flash("رمز جدید حداقل ۴ نویسه باشد و با تکرار آن یکی باشد.", "error")
        else:
            query("UPDATE admins SET password_hash = %s WHERE username = %s",
                  (generate_password_hash(new), user))
            flash("رمز عبور تغییر کرد.", "success")
            return redirect(url_for("panel"))
    return render_template("password.html")


@app.route("/about")
def about():
    return render_template("about.html")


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
