"""Контент төлөвлөгөөг Excel (.xlsx) файлаас уншиж, пост болгон бэлтгэх.

Энд зөвхөн файлыг уншиж, шалгана. Supabase руу бичих нь app.py-д байна.
"""

import io
import re
from datetime import date, datetime

MAX_ROWS = 1000

# Excel-ийн баганын нэр → өгөгдлийн сангийн нэр.
# Хүмүүс баганаа өөр өөрөөр нэрлэдэг тул хэд хэдэн хувилбарыг зөвшөөрнө.
HEADERS = {
    "plan_no": ["дугаар", "№", "no", "no.", "#", "д/д", "id"],
    "post_date": ["огноо", "date", "нийтлэх огноо"],
    "platform": ["платформ", "platform", "суваг"],
    "post_format": ["хэлбэр", "format", "төрөл"],
    "title": ["сэдэв", "topic", "гарчиг"],
    "body": ["гол санаа", "санаа", "main idea", "агуулга"],
    "image_idea": ["зургийн санаа", "зураг", "image idea", "visual"],
}
LABELS = {
    "plan_no": "Дугаар", "post_date": "Огноо", "platform": "Платформ",
    "post_format": "Хэлбэр", "title": "Сэдэв", "body": "Гол санаа", "image_idea": "Зургийн санаа",
}
REQUIRED = ["plan_no", "post_date", "title"]
MAX_LEN = {"plan_no": 50, "platform": 50, "post_format": 50, "title": 200,
           "body": 3000, "image_idea": 1000}


class PlanError(Exception):
    """Файлыг бүхэлд нь уншиж чадахгүй үеийн алдаа (хэрэглэгчид харуулах текст)."""


def _norm(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().strip(":").casefold()


def _find_header(rows: list) -> tuple[int, dict]:
    """Эхний 10 мөрөөс баганын нэрстэй мөрийг хайж, {талбар: баганын дугаар} буцаана."""
    lookup = {alias: field for field, aliases in HEADERS.items() for alias in aliases}
    for i, row in enumerate(rows[:10]):
        cols = {}
        for j, cell in enumerate(row):
            field = lookup.get(_norm(cell))
            if field and field not in cols:
                cols[field] = j
        if "title" in cols:
            return i, cols
    raise PlanError("«Сэдэв» гэсэн баганатай мөр олдсонгүй. Эхний мөрөнд баганын нэрсийг бичнэ үү: "
                    + ", ".join(LABELS.values()) + ".")


def _plan_no(value) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value or "").strip()


def _date(value) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()
    m = re.fullmatch(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", text)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        except ValueError:
            return None
    return None


def read_plan(data: bytes) -> tuple[list, list]:
    """Excel файлыг уншиж (бэлэн постууд, мөрийн алдаанууд) буцаана."""
    try:
        import openpyxl  # noqa: PLC0415 – зөвхөн хэрэгтэй үед ачаална
    except ImportError as e:
        raise PlanError("Excel уншигч суугаагүй байна: .venv/bin/pip install openpyxl defusedxml") from e
    try:
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # эвдэрсэн, эсвэл Excel биш файл
        raise PlanError("Файлыг уншиж чадсангүй. Excel (.xlsx) файл сонгоно уу.") from e
    try:
        sheet = book.worksheets[0]
        rows = []
        for row in sheet.iter_rows(values_only=True):
            rows.append(list(row))
            if len(rows) > MAX_ROWS + 10:
                raise PlanError(f"Нэг удаад {MAX_ROWS}-аас олон мөр оруулах боломжгүй.")
    finally:
        book.close()

    header_at, cols = _find_header(rows)
    missing = [LABELS[f] for f in REQUIRED if f not in cols]
    if missing:
        raise PlanError("Дараах багана алга: " + ", ".join(missing) + ".")

    posts, errors = [], []
    for n, row in enumerate(rows[header_at + 1:], start=header_at + 2):
        def cell(field):
            j = cols.get(field)
            return row[j] if j is not None and j < len(row) else None

        if all(v is None or str(v).strip() == "" for v in row):
            continue  # хоосон мөр
        post = {
            "plan_no": _plan_no(cell("plan_no")),
            "post_date": _date(cell("post_date")),
            "platform": str(cell("platform") or "").strip().casefold() or None,
            "post_format": str(cell("post_format") or "").strip() or None,
            "title": str(cell("title") or "").strip(),
            "body": str(cell("body") or "").strip(),
            "image_idea": str(cell("image_idea") or "").strip() or None,
        }
        problems = []
        if not post["plan_no"]:
            problems.append("дугаар хоосон")
        if not post["title"]:
            problems.append("сэдэв хоосон")
        if cell("post_date") not in (None, "") and post["post_date"] is None:
            problems.append("огноо буруу (жишээ: 2027-01-15)")
        elif post["post_date"] is None:
            problems.append("огноо хоосон")
        for field, limit in MAX_LEN.items():
            if post[field] and len(post[field]) > limit:
                problems.append(f"{LABELS[field].lower()} {limit} тэмдэгтээс урт")
        if problems:
            errors.append(f"{n}-р мөр: " + ", ".join(problems))
        else:
            post["status"] = "draft"
            post["_row"] = n
            posts.append(post)
    return posts, errors


def split_duplicates(posts: list, existing_numbers: set) -> tuple[list, list]:
    """(шинэ постууд, давхардсан постууд). Файлд 2 удаа байвал эхнийх нь л орно."""
    new, dup, seen = [], [], set(existing_numbers)
    for p in posts:
        (dup if p["plan_no"] in seen else new).append(p)
        seen.add(p["plan_no"])
    return new, dup
