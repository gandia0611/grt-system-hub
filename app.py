"""GRT самбар – нэвтрэх хуудастай энгийн самбар.

Ажиллуулах:  .venv/bin/python app.py   →   http://127.0.0.1:8000
"""

import functools
import hmac
import json
import os
import re
import secrets
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import bcrypt
import certifi

import content_plan
from flask import (
    Flask, abort, flash, redirect, render_template_string, request, session, url_for,
)

BASE_DIR = Path(__file__).resolve().parent


# ---------------------------------------------------------------------------
# .env файлаас хаяг, түлхүүр унших
# ---------------------------------------------------------------------------
def load_env(path: Path) -> dict:
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


ENV = load_env(BASE_DIR / ".env")
SUPABASE_URL = ENV["SUPABASE_URL"].rstrip("/")
SUPABASE_KEY = ENV["SUPABASE_SECRET_KEY"]


# ---------------------------------------------------------------------------
# Supabase-аас мэдээлэл авах (зөвхөн унших)
# ---------------------------------------------------------------------------
SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())


def supabase_request(method: str, table: str, params: dict, body: dict | None = None,
                     prefer: str = "return=minimal") -> list:
    headers = {"apikey": SUPABASE_KEY, "Accept": "application/json", "Prefer": prefer}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        f"{SUPABASE_URL}/rest/v1/{table}?{urllib.parse.urlencode(params)}",
        data=data, headers=headers, method=method,
    )
    with urllib.request.urlopen(req, timeout=10, context=SSL_CONTEXT) as resp:
        raw = resp.read()
    return json.loads(raw.decode("utf-8")) if raw else []


def supabase_get(table: str, params: dict) -> list:
    return supabase_request("GET", table, params)


# Засах, устгах үед үргэлж нэг мөрийг id-аар нь заана (id нь тоо байх ёстой),
# ингэснээр "бүх мөрийг устгах" гэх мэт алдаа гарахгүй.
def supabase_insert(table: str, body: dict) -> None:
    supabase_request("POST", table, {}, body)


# Өөрчлөгдсөн мөр байсан эсэхийг (True/False) буцаана – мөр хэн нэгэнд
# аль хэдийн устгагдсан бол "хадгалагдлаа" гэж худлаа хэлэхгүй.
def supabase_update(table: str, row_id: int, body: dict) -> bool:
    return bool(supabase_request("PATCH", table, {"id": f"eq.{int(row_id)}", "select": "id"},
                                 body, prefer="return=representation"))


def supabase_delete(table: str, row_id: int) -> bool:
    return bool(supabase_request("DELETE", table, {"id": f"eq.{int(row_id)}", "select": "id"},
                                 prefer="return=representation"))


# Хэрэглэгч олдоогүй үед ч адил хугацаа зарцуулж, "ийм и-мэйл байна уу"
# гэдгийг таахаас сэргийлэх хуурамч hash.
DUMMY_HASH = bcrypt.hashpw(b"dummy-password", bcrypt.gensalt(12))


def log_db_error(where: str, e: Exception) -> None:
    if isinstance(e, urllib.error.HTTPError):
        detail = f"HTTP {e.code} {e.reason}"
    elif isinstance(e, urllib.error.URLError):
        detail = f"сүлжээний алдаа: {e.reason}"
    else:
        detail = f"{type(e).__name__}: {e}"
    print(f"[Supabase алдаа] {where} – {detail}", flush=True)


def check_login(email: str, password: str) -> bool:
    rows = supabase_get("users", {"select": "password_hash", "email": f"eq.{email}", "limit": "1"})
    stored = rows[0]["password_hash"].encode() if rows else DUMMY_HASH
    ok = bcrypt.checkpw(password.encode("utf-8"), stored)
    return ok and bool(rows)


# ---------------------------------------------------------------------------
# Олон удаа буруу оролдохоос хамгаалах (IP тус бүр 15 минутад 5 удаа)
# ---------------------------------------------------------------------------
FAILED: dict[str, list[float]] = {}
MAX_TRIES, WINDOW = 5, 15 * 60


def too_many_tries(ip: str) -> bool:
    now = time.time()
    FAILED[ip] = [t for t in FAILED.get(ip, []) if now - t < WINDOW]
    return len(FAILED[ip]) >= MAX_TRIES


# ---------------------------------------------------------------------------
# Flask апп
# ---------------------------------------------------------------------------
app = Flask(__name__)
app.config.update(
    SECRET_KEY=secrets.token_hex(32),       # Сервер дахин асахад бүгд дахин нэвтэрнэ
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=8 * 60 * 60,  # 8 цаг
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,      # Хуулах файл 5 MB-аас ихгүй
)


def csrf_token() -> str:
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


def check_csrf():
    sent = request.form.get("csrf", "")
    expected = session.get("csrf", "")
    # Хоосон токеныг хэзээ ч зөвшөөрөхгүй (шинэ хөтөч хоосон "" илгээж болно).
    if not sent or not expected or not hmac.compare_digest(sent, expected):
        abort(400)


@app.after_request
def security_headers(resp):
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/", methods=["GET", "POST"])
def login():
    if session.get("user"):
        return redirect(url_for("drafts"))

    error = None
    if request.method == "POST":
        check_csrf()
        ip = request.remote_addr or "?"
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if too_many_tries(ip):
            error = "Хэт олон удаа буруу оролдлоо. 15 минутын дараа дахин оролдоно уу."
        elif not email or not password:
            error = "И-мэйл, нууц үгээ оруулна уу."
        else:
            try:
                ok = check_login(email, password)
            except (urllib.error.URLError, KeyError, ValueError) as e:
                log_db_error("нэвтрэх", e)
                ok = None
            if ok is None:
                error = "Өгөгдлийн сантай холбогдож чадсангүй. Дараа дахин оролдоно уу."
            elif ok:
                session.clear()
                session.permanent = True
                session["user"] = email
                FAILED.pop(ip, None)
                return redirect(url_for("drafts"))
            else:
                FAILED.setdefault(ip, []).append(time.time())
                error = "И-мэйл эсвэл нууц үг буруу байна."

    return render_template_string(LOGIN_HTML, error=error, csrf=csrf_token())


NAV = [
    ("drafts", "Контент"),
    ("facebook", "Facebook"),
    ("chat", "Чат"),
    ("bookings", "Захиалга"),
    ("services", "Үйлчилгээ"),
    ("staff", "Ажилтан"),
]
UB_TZ = timezone(timedelta(hours=8))  # Монгол улс: UTC+8, зуны цаггүй


@app.template_filter("ub_time")
def ub_time(value):
    try:
        return datetime.fromisoformat(value).astimezone(UB_TZ).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return value or "—"


def render_page(active: str, title: str, body: str, **ctx):
    return render_template_string(
        PAGE_START + body + PAGE_END,
        active=active, title=title, nav=NAV, user=session["user"], csrf=csrf_token(), **ctx,
    )


@app.route("/drafts")
def drafts():
    if not session.get("user"):
        return redirect(url_for("login"))
    error = None
    try:
        rows = supabase_get(
            "content_drafts",
            {"select": "*", "order": "created_at.desc"},
        )
    except (urllib.error.URLError, ValueError) as e:
        log_db_error("ноорог постууд", e)
        rows, error = [], "Ноорог постуудыг авч чадсангүй."
    return render_page("drafts", "Контент", DRAFTS_BODY, rows=rows, error=error,
                       heading="Ноорог постууд", back="drafts")


# Ноорог постыг батлах / татгалзах.
# Зөвхөн «Хүлээгдэж буй» (draft) төлөвтэй постыг солино – өөр хүн аль хэдийн
# шийдсэн бол давхар өөрчлөхгүй.
REVIEW_ACTIONS = {
    "approve": ("ready", "Пост батлагдлаа."),
    "reject": ("rejected", "Постоос татгалзлаа."),
}


@app.route("/drafts/<int:rid>/review", methods=["POST"])
def review_draft(rid):
    if not session.get("user"):
        return redirect(url_for("login"))
    check_csrf()
    action = REVIEW_ACTIONS.get(request.form.get("decision", ""))
    if action is None:
        abort(400)
    new_status, ok_text = action
    back = url_for("facebook" if request.form.get("back") == "facebook" else "drafts")
    try:
        changed = supabase_request(
            "PATCH", "content_drafts",
            {"id": f"eq.{int(rid)}", "status": "eq.draft", "select": "id"},
            {"status": new_status, "updated_at": datetime.now(timezone.utc).isoformat()},
            prefer="return=representation",
        )
    except (urllib.error.URLError, ValueError) as e:
        log_db_error("ноорог батлах/татгалзах", e)
        if isinstance(e, urllib.error.HTTPError) and e.code == 400 and new_status == "rejected":
            flash("Татгалзсан төлөв өгөгдлийн санд алга. «supabase_run_all.sql» "
                  "файлыг Supabase дээр ажиллуулна уу.", "error")
        else:
            flash("Төлөвийг сольж чадсангүй. Дахин оролдоно уу.", "error")
        return redirect(back)
    if changed:
        flash(ok_text, "ok")
    else:
        flash("Энэ пост аль хэдийн шийдэгдсэн эсвэл устсан байна.", "error")
    return redirect(back)


# ---------------------------------------------------------------------------
# Контент төлөвлөгөөг Excel-ээс оруулах
# 1) файл сонгох → 2) "N пост орно, оруулах уу?" гэж асуух → 3) хадгалах
# Уншсан мөрүүдийг баталгаажуулах хүртэл сервер дээр 15 минут хадгална.
# ---------------------------------------------------------------------------
PENDING_IMPORTS: dict[str, dict] = {}
IMPORT_TTL = 15 * 60
PLAN_SQL_MISSING = ("Хүснэгтэд шинэ багана алга. «supabase_content_plan.sql» файлыг "
                    "Supabase дээр ажиллуулна уу.")


def plan_db_error(e: Exception, default: str) -> str:
    if isinstance(e, urllib.error.HTTPError) and e.code == 400:
        return PLAN_SQL_MISSING
    return default


@app.route("/drafts/import", methods=["GET", "POST"])
def import_plan():
    if not session.get("user"):
        return redirect(url_for("login"))
    if request.method == "GET":
        return render_page("drafts", "Төлөвлөгөө оруулах", IMPORT_BODY, error=None)

    check_csrf()
    upload = request.files.get("file")
    def again(msg):
        return render_page("drafts", "Төлөвлөгөө оруулах", IMPORT_BODY, error=msg)
    if not upload or not upload.filename:
        return again("Excel файлаа сонгоно уу.")
    if not upload.filename.lower().endswith(".xlsx"):
        return again("Зөвхөн Excel (.xlsx) файл оруулна. Хуучин .xls бол Excel-ээр нээгээд "
                     "«Save As → .xlsx» хийнэ үү.")
    try:
        posts, row_errors = content_plan.read_plan(upload.read())
    except content_plan.PlanError as e:
        return again(str(e))
    try:
        existing = supabase_get("content_drafts", {"select": "plan_no", "plan_no": "not.is.null"})
    except (urllib.error.URLError, ValueError) as e:
        log_db_error("төлөвлөгөө: дугаар шалгах", e)
        return again(plan_db_error(e, "Өгөгдлийн сантай холбогдож чадсангүй. Дахин оролдоно уу."))
    new, dup = content_plan.split_duplicates(posts, {r["plan_no"] for r in existing})

    now = time.time()
    for key in [k for k, v in PENDING_IMPORTS.items() if now - v["at"] > IMPORT_TTL]:
        PENDING_IMPORTS.pop(key, None)
    token = secrets.token_urlsafe(16)
    PENDING_IMPORTS[token] = {"user": session["user"], "at": now, "posts": new}
    return render_page(
        "drafts", "Төлөвлөгөө оруулах", IMPORT_PREVIEW_BODY,
        token=token, new=new, dup=dup, row_errors=row_errors, filename=upload.filename,
    )


@app.route("/drafts/import/confirm", methods=["POST"])
def import_plan_confirm():
    if not session.get("user"):
        return redirect(url_for("login"))
    check_csrf()
    job = PENDING_IMPORTS.pop(request.form.get("token", ""), None)
    if not job or job["user"] != session["user"] or time.time() - job["at"] > IMPORT_TTL:
        flash("Хугацаа дууссан байна. Файлаа дахин сонгоно уу.", "error")
        return redirect(url_for("import_plan"))
    rows = [{k: v for k, v in p.items() if not k.startswith("_")} for p in job["posts"]]
    if not rows:
        flash("Шинээр нэмэх пост байсангүй.", "ok")
        return redirect(url_for("drafts"))
    try:
        # on_conflict + ignore-duplicates: энэ хооронд ижил дугаар орсон бол алгасна.
        added = supabase_request(
            "POST", "content_drafts", {"on_conflict": "plan_no", "select": "id"}, rows,
            prefer="resolution=ignore-duplicates,return=representation",
        )
    except (urllib.error.URLError, ValueError) as e:
        log_db_error("төлөвлөгөө: хадгалах", e)
        flash(plan_db_error(e, "Хадгалж чадсангүй. Дахин оролдоно уу."), "error")
        return redirect(url_for("drafts"))
    skipped = len(rows) - len(added)
    msg = f"{len(added)} пост нэмэгдлээ."
    if skipped:
        msg += f" {skipped} пост яг одоо давхардсан тул алгаслаа."
    flash(msg, "ok")
    return redirect(url_for("drafts"))


@app.route("/bookings")
def bookings():
    if not session.get("user"):
        return redirect(url_for("login"))
    error = None
    try:
        rows = supabase_get(
            "bookings",
            {
                "select": "id,customer_name,phone,email,service,booking_time,status,note",
                "order": "booking_time.desc",
            },
        )
    except (urllib.error.URLError, ValueError) as e:
        log_db_error("захиалга", e)
        rows, error = [], "Захиалгуудыг авч чадсангүй."
    return render_page("bookings", "Захиалга", BOOKINGS_BODY, rows=rows, error=error)


@app.route("/facebook")
def facebook():
    if not session.get("user"):
        return redirect(url_for("login"))
    return render_page("facebook", "Facebook", SOON_BODY, heading="Facebook")


@app.route("/chat")
def chat():
    if not session.get("user"):
        return redirect(url_for("login"))
    return render_page("chat", "Чат", SOON_BODY, heading="Чат")


# ---------------------------------------------------------------------------
# Үйлчилгээ, Ажилтан – нэмэх, засах, устгах, хайх
# Хоёр цэс нэг кодоор ажиллана; зөвхөн доорх тохиргоо нь ялгаатай.
# ---------------------------------------------------------------------------
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[0-9+\- ]{6,20}$")

ENTITIES = {
    "services": {
        "table": "services",
        "sql_file": "supabase_service_staff.sql",
        "title": "Үйлчилгээ",
        "add_title": "Шинэ үйлчилгээ нэмэх",
        "edit_title": "Үйлчилгээ засах",
        "name_field": "name",
        "empty": "Одоогоор үйлчилгээ алга.",
        "fields": [
            {"name": "name", "label": "Нэр", "kind": "text", "required": True, "max": 100},
            {"name": "description", "label": "Тайлбар", "kind": "textarea", "max": 500},
            {"name": "price", "label": "Үнэ (₮)", "kind": "int", "required": True, "min": 0, "max": 9},
            {"name": "duration_minutes", "label": "Үргэлжлэх хугацаа (минут)", "kind": "int",
             "required": True, "min": 1, "max": 9},
            {"name": "is_active", "label": "Идэвхтэй", "kind": "bool"},
        ],
        "columns": [
            {"label": "Нэр", "field": "name"},
            {"label": "Тайлбар", "field": "description"},
            {"label": "Үнэ", "field": "price", "fmt": "money", "nowrap": True},
            {"label": "Хугацаа", "field": "duration_minutes", "fmt": "minutes", "nowrap": True},
            {"label": "Төлөв", "field": "is_active", "fmt": "active"},
        ],
    },
    "staff": {
        "table": "staff",
        "sql_file": "supabase_service_staff.sql",
        "title": "Ажилтан",
        "add_title": "Шинэ ажилтан нэмэх",
        "edit_title": "Ажилтан засах",
        "name_field": "full_name",
        "empty": "Одоогоор ажилтан алга.",
        "fields": [
            {"name": "full_name", "label": "Нэр", "kind": "text", "required": True, "max": 100},
            {"name": "position", "label": "Албан тушаал", "kind": "text", "required": True, "max": 100},
            {"name": "phone", "label": "Утас", "kind": "phone", "required": True, "max": 20},
            {"name": "email", "label": "И-мэйл", "kind": "email", "max": 100},
            {"name": "is_active", "label": "Идэвхтэй", "kind": "bool"},
        ],
        "columns": [
            {"label": "Нэр", "field": "full_name"},
            {"label": "Албан тушаал", "field": "position"},
            {"label": "Утас", "field": "phone", "nowrap": True},
            {"label": "И-мэйл", "field": "email"},
            {"label": "Төлөв", "field": "is_active", "fmt": "active"},
        ],
    },
}

TABLE_MISSING = (
    "Хүснэгт олдсонгүй. «{file}» файлыг "
    "Supabase дээр ажиллуулсан эсэхээ шалгана уу."
)


@app.template_filter("money")
def money(value):
    try:
        return f"{int(value):,}".replace(",", " ") + " ₮"
    except (TypeError, ValueError):
        return "—"


def login_required(view):
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("user"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


def db_message(e: Exception, default: str, sql_file: str) -> str:
    if isinstance(e, urllib.error.HTTPError) and e.code == 404:
        return TABLE_MISSING.format(file=sql_file)
    return default


def parse_form(fields: list, form) -> tuple[dict, dict, list]:
    """Формоос ирсэн утгыг шалгаж, (өгөгдлийн санд бичих, дахин харуулах, алдаанууд) буцаана."""
    values, shown, errors = {}, {}, []
    for f in fields:
        name, label, kind = f["name"], f["label"], f["kind"]
        if kind == "bool":
            values[name] = shown[name] = form.get(name) == "on"
            continue
        text = form.get(name, "").strip()
        shown[name] = text
        if not text:
            values[name] = None
            if f.get("required"):
                errors.append(f"«{label}» заавал бөглөнө үү.")
        elif kind == "int":
            if not re.fullmatch(r"[0-9]{1,9}", text):
                errors.append(f"«{label}» зөвхөн бүхэл тоо байна.")
            elif int(text) < f.get("min", 0):
                errors.append(f"«{label}» {f['min']}-ээс багагүй тоо байна.")
            elif "limit" in f and int(text) > f["limit"]:
                errors.append(f"«{label}» {f['limit']}-аас ихгүй тоо байна.")
            else:
                values[name] = int(text)
        elif kind == "date":
            try:
                values[name] = date.fromisoformat(text).isoformat()
            except ValueError:
                errors.append(f"«{label}» зөв огноо биш байна.")
        elif len(text) > f["max"]:
            errors.append(f"«{label}» {f['max']} тэмдэгтээс хэтэрсэн байна.")
        elif kind == "email" and not EMAIL_RE.match(text):
            errors.append(f"«{label}» зөв и-мэйл хаяг биш байна.")
        elif kind == "phone" and not PHONE_RE.match(text):
            errors.append(f"«{label}» зөвхөн тоо, «+», «-» агуулсан 6–20 тэмдэгт байна.")
        else:
            values[name] = text
    return values, shown, errors


def row_matches(row: dict, fields: list, query: str) -> bool:
    query = query.casefold()
    return any(
        query in str(row.get(f["name"]) or "").casefold()
        for f in fields if f["kind"] != "bool"
    )


def fetch_one(table: str, row_id: int) -> dict:
    rows = supabase_get(table, {"select": "*", "id": f"eq.{row_id}", "limit": "1"})
    if not rows:
        abort(404)
    return rows[0]


def make_crud(kind: str, cfg: dict):
    table, fields, title = cfg["table"], cfg["fields"], cfg["title"]

    def db_msg(e: Exception, default: str) -> str:
        return db_message(e, default, cfg["sql_file"])

    def form_page(page_title, action, form, errors):
        return render_page(
            kind, page_title, FORM_BODY,
            cfg=cfg, kind=kind, page_title=page_title, action=action, form=form, errors=errors,
        )

    def failed(where: str, e: Exception, default: str):
        log_db_error(f"{title}: {where}", e)
        flash(db_msg(e, default), "error")
        return redirect(url_for(kind))

    @login_required
    def list_view():
        q = request.args.get("q", "").strip()[:100]
        rows, error = [], None
        try:
            rows = supabase_get(table, {"select": "*", "order": "id.asc"})
        except (urllib.error.URLError, ValueError) as e:
            log_db_error(f"{title}: унших", e)
            error = db_msg(e, f"{title} авч чадсангүй.")
        if q:
            rows = [r for r in rows if row_matches(r, fields, q)]
        return render_page(kind, title, LIST_BODY, cfg=cfg, kind=kind, rows=rows, q=q, error=error)

    @login_required
    def new_view():
        action = url_for(f"{kind}_new")
        if request.method == "POST":
            check_csrf()
            values, shown, errors = parse_form(fields, request.form)
            if not errors:
                try:
                    supabase_insert(table, values)
                except (urllib.error.URLError, ValueError) as e:
                    log_db_error(f"{title}: нэмэх", e)
                    errors.append(db_msg(e, "Хадгалж чадсангүй. Дахин оролдоно уу."))
                else:
                    flash(f"{title} нэмэгдлээ.", "ok")
                    return redirect(url_for(kind))
            return form_page(cfg["add_title"], action, shown, errors)
        blank = {f["name"]: (f["kind"] == "bool") or "" for f in fields}
        return form_page(cfg["add_title"], action, blank, [])

    @login_required
    def edit_view(rid):
        try:
            row = fetch_one(table, rid)
        except (urllib.error.URLError, ValueError) as e:
            return failed("унших", e, "Мэдээллийг авч чадсангүй.")
        action = url_for(f"{kind}_edit", rid=rid)
        if request.method == "POST":
            check_csrf()
            values, shown, errors = parse_form(fields, request.form)
            if not errors:
                try:
                    changed = supabase_update(table, rid, values)
                except (urllib.error.URLError, ValueError) as e:
                    log_db_error(f"{title}: засах", e)
                    errors.append(db_msg(e, "Хадгалж чадсангүй. Дахин оролдоно уу."))
                else:
                    if changed:
                        flash(f"{title} хадгалагдлаа.", "ok")
                    else:
                        flash("Энэ бүртгэл устгагдсан байна. Хадгалагдсангүй.", "error")
                    return redirect(url_for(kind))
            return form_page(cfg["edit_title"], action, shown, errors)
        current = {
            f["name"]: bool(row.get(f["name"])) if f["kind"] == "bool"
            else "" if row.get(f["name"]) is None else str(row[f["name"]])
            for f in fields
        }
        return form_page(cfg["edit_title"], action, current, [])

    @login_required
    def delete_view(rid):
        try:
            row = fetch_one(table, rid)
        except (urllib.error.URLError, ValueError) as e:
            return failed("унших", e, "Мэдээллийг авч чадсангүй.")
        if request.method == "POST":
            check_csrf()
            try:
                deleted = supabase_delete(table, rid)
            except (urllib.error.URLError, ValueError) as e:
                return failed("устгах", e, "Устгаж чадсангүй. Дахин оролдоно уу.")
            if deleted:
                flash(f"{title} устгагдлаа.", "ok")
            else:
                flash("Энэ бүртгэл аль хэдийн устгагдсан байна.", "error")
            return redirect(url_for(kind))
        return render_page(
            kind, "Устгах", DELETE_BODY,
            cfg=cfg, kind=kind, rid=rid, name=row.get(cfg["name_field"]) or "—",
        )

    return list_view, new_view, edit_view, delete_view


for _kind, _cfg in ENTITIES.items():
    _list, _new, _edit, _delete = make_crud(_kind, _cfg)
    app.add_url_rule(f"/{_kind}", _kind, _list)
    app.add_url_rule(f"/{_kind}/new", f"{_kind}_new", _new, methods=["GET", "POST"])
    app.add_url_rule(f"/{_kind}/<int:rid>/edit", f"{_kind}_edit", _edit, methods=["GET", "POST"])
    app.add_url_rule(f"/{_kind}/<int:rid>/delete", f"{_kind}_delete", _delete, methods=["GET", "POST"])


@app.route("/logout", methods=["POST"])
def logout():
    check_csrf()
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# Хуудаснууд
# ---------------------------------------------------------------------------
HEAD = """<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" type="image/svg+xml" href="{{ url_for('static', filename='brand/icon-colour.svg') }}">
<link rel="stylesheet" href="{{ url_for('static', filename='fonts/montserrat.css') }}">"""

# Брэнд бүкийн 4 өнгө, Montserrat үсэг. Градиент, сүүдэр хэрэглэхгүй.
BASE_CSS = """
:root{--grt-neutral:#F3F1E8;--grt-primary:#17543D;--grt-secondary:#83B84E;--grt-accent:#D9A441;
      --grt-font:"Montserrat",sans-serif;--grt-weight-heading:600;--grt-weight-body:400}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;font-family:var(--grt-font);font-weight:var(--grt-weight-body);font-size:16px;
     line-height:1.5;background:var(--grt-neutral);color:var(--grt-primary)}
h1,h2,label,.btn,.tag,.brand-title{font-weight:var(--grt-weight-heading)}
:focus-visible{outline:3px solid var(--grt-primary);outline-offset:2px}
.btn{display:inline-block;background:var(--grt-primary);color:var(--grt-neutral);
     border:2px solid var(--grt-primary);border-radius:10px;padding:11px 18px;
     font-family:inherit;font-size:15px;cursor:pointer}
.btn:hover{background:var(--grt-neutral);color:var(--grt-primary)}
.error{border:2px solid var(--grt-primary);border-left:8px solid var(--grt-accent);
       border-radius:10px;padding:12px 14px;margin-bottom:18px;font-size:14px}
"""

LOGIN_HTML = """<!doctype html>
<html lang="mn"><head>""" + HEAD + """
<title>Нэвтрэх – GRT самбар</title>
<style>""" + BASE_CSS + """
.split{min-height:100vh;display:grid;grid-template-columns:minmax(320px,5fr) 6fr}
.panel{background:var(--grt-primary);color:var(--grt-neutral);padding:48px;display:flex;
       flex-direction:column;justify-content:space-between;gap:40px}
.panel img{display:block;width:300px;max-width:100%;height:auto}
.panel .slogan{font-size:28px;line-height:1.25;font-weight:var(--grt-weight-heading);margin:0 0 16px}
.panel .rule{width:48px;height:4px;background:var(--grt-accent);margin:0 0 16px}
.panel .field{margin:0;font-size:12px;letter-spacing:.12em}
.formside{display:flex;align-items:center;justify-content:center;padding:32px 24px}
form.card{width:100%;max-width:380px}
h1{margin:0 0 6px;font-size:28px;line-height:1.2}
p.sub{margin:0 0 28px;font-size:15px}
label{display:block;font-size:14px;margin-bottom:6px}
input{width:100%;padding:11px 12px;border:2px solid var(--grt-primary);border-radius:10px;
      font-family:inherit;font-size:15px;color:var(--grt-primary);background:var(--grt-neutral);
      margin-bottom:18px}
input:focus{outline:4px solid var(--grt-secondary);outline-offset:0}
.btn{width:100%}
@media(max-width:800px){
  .split{grid-template-columns:1fr}
  .panel{padding:28px 24px;gap:24px}
  .panel .slogan{font-size:20px;margin-bottom:12px}
  .formside{align-items:flex-start;padding-top:36px}
}
</style></head><body>
<div class="split">
  <aside class="panel">
    <img src="{{ url_for('static', filename='brand/logo-white.svg') }}" alt="GR Technologies">
    <div>
      <p class="slogan">Газар. Ус. Ирээдүйг сэргээнэ.</p>
      <div class="rule"></div>
      <p class="field">БАЙГАЛЬ ОРЧНЫ НӨХӨН СЭРГЭЭЛТ</p>
    </div>
  </aside>
  <div class="formside">
    <form class="card" method="post" autocomplete="on">
      <h1>Нэвтрэх</h1><p class="sub">Тавтай морилно уу. И-мэйл, нууц үгээ оруулна уу.</p>
      {% if error %}<div class="error" role="alert">{{ error }}</div>{% endif %}
      <input type="hidden" name="csrf" value="{{ csrf }}">
      <label for="email">И-мэйл</label>
      <input id="email" name="email" type="email" required autofocus>
      <label for="password">Нууц үг</label>
      <input id="password" name="password" type="password" required>
      <button class="btn" type="submit">Нэвтрэх</button>
    </form>
  </div>
</div>
</body></html>"""

PAGE_START = """<!doctype html>
<html lang="mn"><head>""" + HEAD + """
<title>{{ title }} – GRT самбар</title>
<style>""" + BASE_CSS + """
header{background:var(--grt-primary);color:var(--grt-neutral);padding:14px 24px;display:flex;
       align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
header .logo{display:flex;align-items:center;gap:12px}
header .logo img{display:block;width:36px;height:36px}
header .brand-title{font-size:18px}
header form{display:flex;align-items:center;gap:14px}
header .who{font-size:14px}
header .btn{background:var(--grt-primary);color:var(--grt-neutral);border-color:var(--grt-neutral);
            padding:7px 14px;font-size:14px}
header .btn:hover{background:var(--grt-neutral);color:var(--grt-primary)}
header :focus-visible{outline-color:var(--grt-neutral)}
.shell{display:flex;min-height:calc(100vh - 68px)}
nav.side{flex:0 0 220px;border-right:2px solid var(--grt-primary);padding:20px 14px;
         display:flex;flex-direction:column;gap:6px}
nav.side a{display:block;padding:10px 14px;border:2px solid transparent;border-radius:10px;
           color:var(--grt-primary);text-decoration:none;font-weight:var(--grt-weight-heading);font-size:15px}
nav.side a:hover{border-color:var(--grt-primary)}
nav.side a[aria-current="page"]{background:var(--grt-primary);color:var(--grt-neutral)}
.content{flex:1;min-width:0;display:flex;flex-direction:column}
main{width:100%;max-width:860px;padding:36px 28px 24px}
main.wide{max-width:1200px}
h1{font-size:28px;line-height:1.2;margin:0 0 6px}
.lead{margin:0 0 24px;font-size:15px}
.post{border:2px solid var(--grt-primary);border-radius:12px;padding:18px 20px;margin-bottom:14px}
.top{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}
.post h2{font-size:18px;line-height:1.3;margin:0 0 8px}
.post p{margin:0 0 12px;line-height:1.6}
.meta{font-size:13px}
.tag{display:inline-flex;align-items:center;gap:7px;font-size:12px;padding:3px 11px;
     border:1.5px solid var(--grt-primary);border-radius:999px;white-space:nowrap}
.tag::before{content:"";width:9px;height:9px;border-radius:50%;background:var(--grt-neutral);
             border:1.5px solid var(--grt-primary)}
.tag.ready::before,.tag.pending::before{background:var(--grt-accent);border-color:var(--grt-accent)}
.tag.published::before,.tag.confirmed::before{background:var(--grt-secondary);border-color:var(--grt-secondary)}
.table-wrap{overflow-x:auto;border:2px solid var(--grt-primary);border-radius:12px}
table{width:100%;border-collapse:collapse;font-size:14px}
th{text-align:left;font-weight:var(--grt-weight-heading);padding:12px 14px;white-space:nowrap;
   border-bottom:2px solid var(--grt-primary)}
td{padding:12px 14px;vertical-align:top;border-bottom:1px solid var(--grt-primary)}
tbody tr:last-child td{border-bottom:none}
td.nowrap{white-space:nowrap}
.soon{border:2px solid var(--grt-primary);border-left:8px solid var(--grt-accent);border-radius:12px;
      padding:28px 24px;max-width:520px}
.soon .big{margin:0 0 6px;font-size:24px;font-weight:var(--grt-weight-heading)}
.soon p{margin:0}
.post form.review{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px}
.tag.rejected{opacity:.7}
.tag.active::before{background:var(--grt-secondary);border-color:var(--grt-secondary)}
a.btn{text-decoration:none}
.btn.ghost{background:var(--grt-neutral);color:var(--grt-primary)}
.btn.ghost:hover{background:var(--grt-primary);color:var(--grt-neutral)}
.btn.small{padding:6px 12px;font-size:13px}
.toolbar{display:flex;gap:12px;flex-wrap:wrap;align-items:center;justify-content:space-between;margin-bottom:20px}
.search{display:flex;gap:8px;flex-wrap:wrap;flex:1 1 320px;max-width:520px}
.search input{flex:1 1 200px}
.notice{border:2px solid var(--grt-primary);border-left:8px solid var(--grt-secondary);
        border-radius:10px;padding:12px 14px;margin-bottom:18px;font-size:14px}
.error ul{margin:6px 0 0;padding-left:20px}
.field{margin-bottom:18px}
.field label{display:block;font-size:14px;margin-bottom:6px}
.field input,.field textarea,.search input{width:100%;padding:11px 12px;border:2px solid var(--grt-primary);
  border-radius:10px;font-family:inherit;font-size:15px;color:var(--grt-primary);background:var(--grt-neutral)}
.field input:focus,.field textarea:focus,.search input:focus{outline:4px solid var(--grt-secondary);outline-offset:0}
.field textarea{min-height:110px;resize:vertical}
.field.check{display:flex;align-items:center;gap:10px}
.field.check input{width:20px;height:20px;padding:0;accent-color:var(--grt-primary)}
.field.check label{margin:0}
form.entity{max-width:560px}
.actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:6px}
.hint{margin:0 0 20px;font-size:13px}
.confirm{border:2px solid var(--grt-primary);border-left:8px solid var(--grt-accent);border-radius:12px;
         padding:24px;max-width:560px}
.confirm .big{margin:0 0 6px;font-size:20px;font-weight:var(--grt-weight-heading);overflow-wrap:anywhere}
.confirm p{margin:0 0 20px}
.empty{font-size:15px}
footer{padding:12px 28px 40px;margin-top:auto;font-size:12px;letter-spacing:.08em}
@media(max-width:720px){
  .shell{flex-direction:column}
  nav.side{flex:none;flex-direction:row;overflow-x:auto;border-right:none;
           border-bottom:2px solid var(--grt-primary);padding:12px 16px}
  nav.side a{white-space:nowrap}
  main{padding:24px 16px 16px}
  footer{padding:12px 16px 32px}
}
</style></head><body>
<header>
  <div class="logo">
    <img src="{{ url_for('static', filename='brand/icon-white.svg') }}" alt="GR Technologies">
    <span class="brand-title">GRT самбар</span>
  </div>
  <form method="post" action="{{ url_for('logout') }}">
    <span class="who">{{ user }}</span>
    <input type="hidden" name="csrf" value="{{ csrf }}">
    <button class="btn" type="submit">Гарах</button>
  </form>
</header>
<div class="shell">
  <nav class="side" aria-label="Үндсэн цэс">
    {% for endpoint, label in nav %}
    <a href="{{ url_for(endpoint) }}"{% if endpoint == active %} aria-current="page"{% endif %}>{{ label }}</a>
    {% endfor %}
  </nav>
  <div class="content">
"""

PAGE_END = """
    <footer>БАЙГАЛЬ ОРЧНЫ НӨХӨН СЭРГЭЭЛТ</footer>
  </div>
</div>
</body></html>"""

FLASH_HTML = """{% for cat, msg in get_flashed_messages(with_categories=true) %}
  <div class="{{ 'notice' if cat == 'ok' else 'error' }}" role="{{ 'status' if cat == 'ok' else 'alert' }}">{{ msg }}</div>
  {% endfor %}"""

DRAFTS_BODY = """<main>
  <h1>{{ heading }} ({{ rows|length }})</h1>
  {% set waiting = rows|selectattr('status', 'equalto', 'draft')|list|length %}
  <p class="lead">Газар. Ус. Ирээдүйг сэргээнэ.</p>
  """ + FLASH_HTML + """
  {% if error %}<div class="error" role="alert">{{ error }}</div>{% endif %}
  {% if back == 'drafts' %}
  <div class="toolbar"><a class="btn" href="{{ url_for('import_plan') }}">Төлөвлөгөө оруулах</a></div>
  {% endif %}
  {% if rows %}<p class="meta">Хүлээгдэж буй: {{ waiting }}</p>{% endif %}
  {% set labels = {'draft':'Хүлээгдэж буй','ready':'Батлагдсан','published':'Нийтэлсэн','rejected':'Татгалзсан'} %}
  {% for r in rows %}
  <div class="post">
    <div class="top"><h2>{{ r.title }}</h2>
      <span class="tag {{ r.status }}">{{ labels.get(r.status, r.status) }}</span></div>
    {% if r.body %}<p>{{ r.body }}</p>{% endif %}
    {% if r.image_idea %}<p class="meta"><strong>Зургийн санаа:</strong> {{ r.image_idea }}</p>{% endif %}
    <div class="meta">
      {%- if r.plan_no %}№ {{ r.plan_no }} · {% endif -%}
      {%- if r.post_date %}Нийтлэх: {{ r.post_date }} · {% endif -%}
      {{ r.platform or '—' }}{% if r.post_format %} · {{ r.post_format }}{% endif %}
      · Нэмсэн: {{ (r.created_at or '')[:16]|replace('T',' ') }}</div>
    {% if r.status == 'draft' %}
    <form class="review" method="post" action="{{ url_for('review_draft', rid=r.id) }}">
      <input type="hidden" name="csrf" value="{{ csrf }}">
      <input type="hidden" name="back" value="{{ back }}">
      <button class="btn small" type="submit" name="decision" value="approve">Батлах</button>
      <button class="btn small ghost" type="submit" name="decision" value="reject">Татгалзах</button>
    </form>
    {% endif %}
  </div>
  {% else %}
  {% if not error %}<p class="empty">Одоогоор ноорог пост алга.</p>{% endif %}
  {% endfor %}
</main>"""

IMPORT_BODY = """<main>
  <h1>Төлөвлөгөө оруулах</h1>
  <p class="lead">Excel файлын мөр бүр нэг пост болж, «Хүлээгдэж буй» төлөвтэй орно.</p>
  """ + FLASH_HTML + """
  {% if error %}<div class="error" role="alert">{{ error }}</div>{% endif %}
  <form class="entity" method="post" action="{{ url_for('import_plan') }}" enctype="multipart/form-data">
    <input type="hidden" name="csrf" value="{{ csrf }}">
    <div class="field">
      <label for="f_file">Excel файл (.xlsx, 5 MB хүртэл)</label>
      <input id="f_file" type="file" name="file" required
             accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet">
    </div>
    <p class="hint">Эхний мөрөнд баганын нэрс: <strong>Дугаар, Огноо, Платформ, Хэлбэр, Сэдэв,
      Гол санаа, Зургийн санаа</strong>. Дугаар, огноо, сэдэв заавал байна.
      Ижил дугаартай пост аль хэдийн байвал дахин орохгүй.</p>
    <div class="actions">
      <button class="btn" type="submit">Шалгах</button>
      <a class="btn ghost" href="{{ url_for('drafts') }}">Болих</a>
    </div>
  </form>
</main>"""

IMPORT_PREVIEW_BODY = """<main class="wide">
  <h1>Оруулах уу?</h1>
  <p class="lead">«{{ filename }}» файлыг шалгалаа.</p>
  <div class="confirm">
    <p class="big">{{ new|length }} шинэ пост нэмэгдэнэ.</p>
    {% if dup %}<p>{{ dup|length }} пост ижил дугаартай аль хэдийн байгаа тул алгасна
      (№ {{ dup|map(attribute='plan_no')|join(', ') }}).</p>{% endif %}
    {% if row_errors %}<p>{{ row_errors|length }} мөрөнд алдаа байгаа тул орохгүй:</p>
      <ul>{% for e in row_errors %}<li>{{ e }}</li>{% endfor %}</ul>{% endif %}
    {% if new %}
    <form class="actions" method="post" action="{{ url_for('import_plan_confirm') }}">
      <input type="hidden" name="csrf" value="{{ csrf }}">
      <input type="hidden" name="token" value="{{ token }}">
      <button class="btn" type="submit">Тийм, {{ new|length }} пост оруулах</button>
      <a class="btn ghost" href="{{ url_for('drafts') }}">Болих</a>
    </form>
    {% else %}
    <div class="actions"><a class="btn" href="{{ url_for('drafts') }}">Буцах</a>
      <a class="btn ghost" href="{{ url_for('import_plan') }}">Өөр файл сонгох</a></div>
    {% endif %}
  </div>
  {% if new %}
  <h2 style="font-size:18px;margin:28px 0 12px">Орох постууд</h2>
  <div class="table-wrap"><table>
    <thead><tr><th>№</th><th>Огноо</th><th>Платформ</th><th>Хэлбэр</th><th>Сэдэв</th>
      <th>Гол санаа</th><th>Зургийн санаа</th></tr></thead>
    <tbody>{% for p in new %}<tr>
      <td class="nowrap">{{ p.plan_no }}</td><td class="nowrap">{{ p.post_date }}</td>
      <td>{{ p.platform or '—' }}</td><td>{{ p.post_format or '—' }}</td><td>{{ p.title }}</td>
      <td>{{ p.body|truncate(120) if p.body else '—' }}</td><td>{{ p.image_idea|truncate(80) if p.image_idea else '—' }}</td>
    </tr>{% endfor %}</tbody>
  </table></div>
  {% endif %}
</main>"""

BOOKINGS_BODY = """<main class="wide">
  <h1>Захиалга ({{ rows|length }})</h1>
  <p class="lead">Цагийг Улаанбаатарын цагаар харуулав.</p>
  {% if error %}<div class="error" role="alert">{{ error }}</div>{% endif %}
  {% set labels = {'pending':'Хүлээгдэж буй','confirmed':'Баталгаажсан','cancelled':'Цуцлагдсан'} %}
  {% if rows %}
  <div class="table-wrap">
    <table>
      <thead><tr>
        <th>Захиалагч</th><th>Утас</th><th>И-мэйл</th><th>Үйлчилгээ</th>
        <th>Цаг</th><th>Төлөв</th><th>Тайлбар</th>
      </tr></thead>
      <tbody>
        {% for r in rows %}
        <tr>
          <td>{{ r.customer_name }}</td>
          <td class="nowrap">{{ r.phone }}</td>
          <td>{{ r.email or '—' }}</td>
          <td>{{ r.service }}</td>
          <td class="nowrap">{{ r.booking_time|ub_time }}</td>
          <td><span class="tag {{ r.status }}">{{ labels.get(r.status, r.status) }}</span></td>
          <td>{{ r.note or '—' }}</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
  </div>
  {% elif not error %}
  <p class="empty">Одоогоор захиалга алга.</p>
  {% endif %}
</main>"""

SOON_BODY = """<main>
  <h1>{{ heading }}</h1>
  <div class="soon">
    <p class="big">Удахгүй</p>
    <p>Энэ хэсгийг бэлтгэж байна.</p>
  </div>
</main>"""

LIST_BODY = """<main class="wide">
  <h1>{{ cfg.title }} ({{ rows|length }})</h1>
  <p class="lead">{% if q %}«{{ q }}» гэж хайсан үр дүн.{% else %}Газар. Ус. Ирээдүйг сэргээнэ.{% endif %}</p>
  """ + FLASH_HTML + """
  {% if error %}<div class="error" role="alert">{{ error }}</div>{% endif %}
  <div class="toolbar">
    <form class="search" method="get" action="{{ url_for(kind) }}" role="search">
      <input type="search" name="q" value="{{ q }}" placeholder="Хайх…" aria-label="Хайх" maxlength="100">
      <button class="btn" type="submit">Хайх</button>
      {% if q %}<a class="btn ghost" href="{{ url_for(kind) }}">Цэвэрлэх</a>{% endif %}
    </form>
    <a class="btn" href="{{ url_for(kind + '_new') }}">Нэмэх</a>
  </div>
  {% if rows %}
  <div class="table-wrap">
    <table>
      <thead><tr>
        {% for c in cfg.columns %}<th>{{ c.label }}</th>{% endfor %}
        <th>Үйлдэл</th>
      </tr></thead>
      <tbody>
        {% for r in rows %}
        <tr>
          {% for c in cfg.columns %}
          {% set v = r[c.field] %}
          <td{% if c.nowrap %} class="nowrap"{% endif %}>
            {%- if c.fmt == 'money' %}{{ v|money }}
            {%- elif c.fmt == 'minutes' %}{{ v }} мин
            {%- elif c.fmt == 'days' %}{{ v }} хоног
            {%- elif c.fmt == 'active' %}<span class="tag {{ 'active' if v else 'inactive' }}">{{ 'Идэвхтэй' if v else 'Идэвхгүй' }}</span>
            {%- else %}{{ v or '—' }}{% endif -%}
          </td>
          {% endfor %}
          <td class="nowrap">
            <a class="btn ghost small" href="{{ url_for(kind + '_edit', rid=r.id) }}">Засах</a>
            <a class="btn ghost small" href="{{ url_for(kind + '_delete', rid=r.id) }}">Устгах</a>
          </td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
  </div>
  {% elif not error %}
  <p class="empty">{% if q %}Хайлтад тохирох зүйл олдсонгүй.{% else %}{{ cfg.empty }}{% endif %}</p>
  {% endif %}
</main>"""

FORM_BODY = """<main>
  <h1>{{ page_title }}</h1>
  <p class="hint">«*» тэмдэгтэй талбарыг заавал бөглөнө.</p>
  {% if errors %}
  <div class="error" role="alert"><strong>Дараахыг засна уу:</strong>
    <ul>{% for e in errors %}<li>{{ e }}</li>{% endfor %}</ul>
  </div>
  {% endif %}
  <form class="entity" method="post" action="{{ action }}" novalidate>
    <input type="hidden" name="csrf" value="{{ csrf }}">
    {% for f in cfg.fields %}
    {% if f.kind == 'bool' %}
    <div class="field check">
      <input id="f_{{ f.name }}" type="checkbox" name="{{ f.name }}"{% if form[f.name] %} checked{% endif %}>
      <label for="f_{{ f.name }}">{{ f.label }}</label>
    </div>
    {% elif f.kind == 'textarea' %}
    <div class="field">
      <label for="f_{{ f.name }}">{{ f.label }}</label>
      <textarea id="f_{{ f.name }}" name="{{ f.name }}" maxlength="{{ f.max }}">{{ form[f.name] }}</textarea>
    </div>
    {% else %}
    <div class="field">
      <label for="f_{{ f.name }}">{{ f.label }}{% if f.required %} *{% endif %}</label>
      <input id="f_{{ f.name }}" name="{{ f.name }}" value="{{ form[f.name] }}" maxlength="{{ f.max }}"
             type="{{ 'email' if f.kind == 'email' else 'tel' if f.kind == 'phone' else 'date' if f.kind == 'date' else 'text' }}"
             {% if f.kind == 'int' %}inputmode="numeric" {% endif %}{% if f.required %}aria-required="true"{% endif %}>
    </div>
    {% endif %}
    {% endfor %}
    <div class="actions">
      <button class="btn" type="submit">Хадгалах</button>
      <a class="btn ghost" href="{{ url_for(kind) }}">Болих</a>
    </div>
  </form>
</main>"""

DELETE_BODY = """<main>
  <h1>Устгах уу?</h1>
  <div class="confirm">
    <p class="big">«{{ name }}» бүртгэлийг устгах уу?</p>
    <p>Устгасны дараа буцааж сэргээх боломжгүй.</p>
    <form class="actions" method="post" action="{{ url_for(kind + '_delete', rid=rid) }}">
      <input type="hidden" name="csrf" value="{{ csrf }}">
      <button class="btn" type="submit">Тийм, устгах</button>
      <a class="btn ghost" href="{{ url_for(kind) }}" autofocus>Болих</a>
    </form>
  </div>
</main>"""

ERROR_HTML = """<!doctype html>
<html lang="mn"><head>""" + HEAD + """
<title>{{ text }} – GRT самбар</title>
<style>""" + BASE_CSS + """
.wrap{min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;
      gap:28px;padding:24px;text-align:center}
.wrap img{display:block;width:280px;max-width:100%;height:auto}
h1{margin:0;font-size:24px;line-height:1.3}
.btn{text-decoration:none}
</style></head><body>
<div class="wrap">
  <img src="{{ url_for('static', filename='brand/logo-colour.svg') }}" alt="GR Technologies">
  <h1>{{ text }}</h1>
  <a class="btn" href="{{ url_for('login') }}">Нүүр хуудас руу буцах</a>
</div>
</body></html>"""

ERROR_TEXT = {
    400: "Хүсэлт буруу байна. Хуудсаа шинэчлээд дахин оролдоно уу.",
    404: "Хуудас олдсонгүй.",
    405: "Энэ үйлдлийг хийх боломжгүй.",
    413: "Файл хэт том байна. 5 MB-аас ихгүй файл сонгоно уу.",
    500: "Алдаа гарлаа. Дахин оролдоно уу.",
}


def error_page(e):
    code = getattr(e, "code", 500)
    text = ERROR_TEXT.get(code, ERROR_TEXT[500])
    return render_template_string(ERROR_HTML, text=text), code


for _code in ERROR_TEXT:
    app.register_error_handler(_code, error_page)


if __name__ == "__main__":
    # Зөвхөн энэ компьютер дээрээс нээгдэнэ (гаднаас хандах боломжгүй).
    app.run(host="127.0.0.1", port=8000, debug=False)
