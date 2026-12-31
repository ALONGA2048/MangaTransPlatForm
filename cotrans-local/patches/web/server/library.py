import os
import argparse
from contextlib import contextmanager
from getpass import getpass
import hashlib
import hmac
import io
import json
from pathlib import Path
import re
import secrets
import sqlite3
from tempfile import TemporaryFile
import time
from typing import Optional
from urllib.parse import quote
from zipfile import ZipFile

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from PIL import Image


router = APIRouter(prefix="/api/library")
HERE = Path(__file__).resolve().parent
RESULT = HERE.parent / "result"
LIBRARY_DATA = HERE.parent / "library-data"
BUILTINS = {
    "oshi-1": ("推しの子", "第 1 話", "JPN", "webp"),
    "oshi-1-cht": ("推しの子", "第 1 話 · 繁中", "CHT", "png"),
    "oshi-1-eng": ("推しの子", "第 1 話 · English", "ENG", "png"),
    "oshi-1-kor": ("推しの子", "第 1 話 · 한국어", "KOR", "png"),
}
LANGUAGES = {"CHT", "ENG", "JPN", "KOR"}
FORMATS = {"PNG": ("png", "image/png"), "JPEG": ("jpg", "image/jpeg"), "WEBP": ("webp", "image/webp")}
COOKIE = "cotrans_library"
SESSION_SECONDS = 7 * 24 * 60 * 60


@contextmanager
def database():
    LIBRARY_DATA.mkdir(exist_ok=True)
    db = sqlite3.connect(LIBRARY_DATA / "library.sqlite3")
    db.row_factory = sqlite3.Row
    try:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (
                name TEXT PRIMARY KEY, password TEXT NOT NULL, role TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY, name TEXT NOT NULL, expires INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS books (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, chapter TEXT NOT NULL,
                lang TEXT NOT NULL, genre TEXT NOT NULL, page_count INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pages (
                book_id TEXT NOT NULL, number INTEGER NOT NULL, format TEXT NOT NULL,
                data BLOB NOT NULL, PRIMARY KEY (book_id, number)
            );
            CREATE TABLE IF NOT EXISTS covers (
                book_id TEXT PRIMARY KEY, format TEXT NOT NULL, data BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chapters (
                book_id TEXT PRIMARY KEY, series_id TEXT NOT NULL, number INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS chapters_series ON chapters(series_id, number);
        """)
        with db:
            yield db
    finally:
        db.close()


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1).hex()


def credentials(name, password):
    name = name.strip().lower()
    if not re.fullmatch(r"[a-z0-9_.-]{3,32}", name) or not 8 <= len(password) <= 128:
        raise HTTPException(400, "帳號限 3–32 個英數字或 ._-，密碼需 8–128 字元。")
    return name


def add_account(db, name, password, role):
    salt = secrets.token_bytes(16)
    try:
        db.execute("INSERT INTO accounts VALUES (?, ?, ?)",
                   (name, salt.hex() + ":" + password_hash(password, salt), role))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "此帳號已存在。")


def account(db, request):
    token = request.cookies.get(COOKIE, "")
    return db.execute("""SELECT accounts.name, role FROM sessions JOIN accounts USING (name)
                         WHERE token = ? AND expires > ?""",
                      (hashlib.sha256(token.encode()).hexdigest(), int(time.time()))).fetchone()


def require_account(db, request, admin=False):
    user = account(db, request)
    if not user:
        raise HTTPException(401, "請先登入。")
    if admin and user["role"] != "admin":
        raise HTTPException(403, "只有管理員可以修改書架。")
    return user


@router.get("/session")
def session(request: Request):
    with database() as db:
        user = account(db, request)
        return dict(user) if user else None


@router.post("/register")
def register(name: str = Form(...), password: str = Form(...)):
    name = credentials(name, password)
    with database() as db:
        add_account(db, name, password, "member")
    return {"name": name}


@router.post("/login")
def login(request: Request, response: Response, name: str = Form(...), password: str = Form(...)):
    name = credentials(name, password)
    with database() as db:
        user = db.execute("SELECT * FROM accounts WHERE name = ?", (name,)).fetchone()
        salt, expected = user["password"].split(":") if user else ("0" * 32, "0" * 128)
        if not hmac.compare_digest(password_hash(password, bytes.fromhex(salt)), expected):
            raise HTTPException(401, "帳號或密碼有誤。")
        now = int(time.time())
        token = secrets.token_urlsafe(32)
        previous = hashlib.sha256(request.cookies.get(COOKIE, "").encode()).hexdigest()
        db.execute("DELETE FROM sessions WHERE expires <= ? OR token = ?", (now, previous))
        db.execute("INSERT INTO sessions VALUES (?, ?, ?)",
                   (hashlib.sha256(token.encode()).hexdigest(), name, now + SESSION_SECONDS))
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite="strict", secure=os.environ.get("PUBLIC_ORIGIN", "").startswith("https://"))
        return {"name": name, "role": user["role"]}


@router.post("/logout")
def logout(request: Request, response: Response):
    with database() as db:
        token = request.cookies.get(COOKIE, "")
        db.execute("DELETE FROM sessions WHERE token = ?", (hashlib.sha256(token.encode()).hexdigest(),))
    response.delete_cookie(COOKIE)
    return {}


def builtin_pages(book_id):
    extension = BUILTINS[book_id][3]
    directories = [HERE / "desk" / "library" / book_id]
    translated = extension == "png"
    if translated:
        directories.insert(0, RESULT / book_id)
        if BUILTINS[book_id][2] in ("ENG", "KOR"):
            directories.insert(0, RESULT / (book_id + "-fit"))
    for directory in directories:
        if translated:
            try:
                status = json.loads((directory / "status.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if status.get("state") != "done" or status.get("done") != 41:
                if directory == RESULT / book_id:
                    return []
                continue
        pages = [directory / f"{i:03}.{extension}" for i in range(41)]
        if all(page.is_file() for page in pages):
            return pages
    return []


def get_book(db, book_id):
    row = db.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    if row and row["page_count"]:
        return dict(row), []
    if book_id in BUILTINS:
        paths = builtin_pages(book_id)
        if paths:
            title, chapter, lang, _ = BUILTINS[book_id]
            book = dict(row) if row else dict(id=book_id, title=title, chapter=chapter, lang=lang, genre="漫畫")
            book["page_count"] = len(paths)
            return book, paths
    raise HTTPException(404, "找不到這一話。")


def chapter_position(db, book_id):
    if book_id in BUILTINS:
        return "oshi-1", 1
    row = db.execute("SELECT series_id, number FROM chapters WHERE book_id = ?", (book_id,)).fetchone()
    return tuple(row) if row else (book_id, 1)


def check_chapter_slot(db, book_id, series_id, number, lang):
    if series_id == "oshi-1" and number == 1 and any(
        key != book_id and builtin[2] == lang for key, builtin in BUILTINS.items()
    ):
        raise HTTPException(409, "這部漫畫已有這個語言及話數的版本。")
    existing = db.execute("""
        SELECT books.id FROM books LEFT JOIN chapters ON books.id = chapters.book_id
        WHERE COALESCE(chapters.series_id, books.id) = ?
          AND COALESCE(chapters.number, 1) = ? AND books.lang = ? AND books.id != ?
    """, (series_id, number, lang, book_id)).fetchone()
    if existing:
        raise HTTPException(409, "這部漫畫已有這個語言及話數的版本。")


@router.get("/books")
def books():
    with database() as db:
        cover_ids = {row["book_id"] for row in db.execute("SELECT book_id FROM covers")}
        ids = [*BUILTINS]
        ids.extend(row["id"] for row in db.execute("SELECT id FROM books ORDER BY rowid DESC") if row["id"] not in BUILTINS)
        catalog = []
        for book_id in ids:
            try:
                book, _ = get_book(db, book_id)
            except HTTPException:
                continue
            series_id, number = chapter_position(db, book_id)
            catalog.append({**book, "series_id": series_id, "chapter_number": number,
                            "has_cover": book_id in cover_ids})
        return catalog


@router.get("/import-options")
def import_options():
    return {"languages": sorted(LANGUAGES)}


def read_image(upload, label):
    data = upload.file.read(16 * 1024 * 1024 + 1)
    if len(data) > 16 * 1024 * 1024:
        raise HTTPException(413, f"{label}上限 16 MiB。")
    try:
        with Image.open(io.BytesIO(data)) as image:
            kind = image.format
            image.verify()
        if kind not in FORMATS:
            raise ValueError()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise HTTPException(400, f"{label}需要有效的 JPG、PNG 或 WebP 圖片。")
    return kind, data


@router.post("/books")
def save_book(request: Request, title: str = Form(...), chapter: str = Form(""),
              lang: str = Form(...), genre: str = Form("漫畫"), book_id: str = Form(""),
              pages: Optional[list[UploadFile]] = File(None),
              cover: Optional[UploadFile] = File(None), replace_pages: bool = Form(False),
              series_id: str = Form(""), chapter_number: int = Form(1)):
    title, chapter, genre = title.strip(), chapter.strip(), genre.strip() or "漫畫"
    with database() as db:
        require_account(db, request, admin=True)
        db.execute("BEGIN IMMEDIATE")
        if not title or len(title) > 70 or len(chapter) > 50 or len(genre) > 30 or lang not in LANGUAGES:
            raise HTTPException(400, "請確認名稱、話數、類型與語言。")
        old, paths = get_book(db, book_id) if book_id else (None, [])
        if not pages and not old:
            raise HTTPException(400, "請選擇漫畫圖片。")
        if old and pages and not replace_pages:
            raise HTTPException(400, "替換漫畫內頁前，請勾選「替換整話內頁」。")
        if pages and len(pages) > 200:
            raise HTTPException(413, "每話最多 200 頁。")

        book_id = book_id or secrets.token_hex(16)
        if old:
            series_id, chapter_number = chapter_position(db, book_id)
            if book_id in BUILTINS and lang != old["lang"]:
                raise HTTPException(400, "內建漫畫的版本語言無法修改。")
        elif series_id:
            if series_id != "oshi-1" and not db.execute(
                "SELECT 1 FROM books WHERE id = ? UNION SELECT 1 FROM chapters WHERE series_id = ?",
                (series_id, series_id)
            ).fetchone():
                raise HTTPException(400, "找不到選擇的漫畫作品。")
            series_id, _ = chapter_position(db, series_id)
        else:
            series_id = book_id
        if not 1 <= chapter_number <= 9999:
            raise HTTPException(400, "話數須介於 1 到 9999。")
        check_chapter_slot(db, book_id, series_id, chapter_number, lang)
        count = len(pages) if pages else (0 if paths else old["page_count"])
        db.execute("""INSERT INTO books VALUES (?, ?, ?, ?, ?, ?)
                      ON CONFLICT(id) DO UPDATE SET title=excluded.title, chapter=excluded.chapter,
                      lang=excluded.lang, genre=excluded.genre, page_count=excluded.page_count""",
                   (book_id, title, chapter, lang, genre, count))
        if book_id not in BUILTINS:
            db.execute("INSERT OR IGNORE INTO chapters VALUES (?, ?, ?)", (book_id, series_id, chapter_number))
        if pages:
            db.execute("DELETE FROM pages WHERE book_id = ?", (book_id,))
            total = 0
            for number, upload in enumerate(pages, 1):
                kind, data = read_image(upload, f"第 {number} 頁")
                total += len(data)
                if total > 300 * 1024 * 1024:
                    raise HTTPException(413, "每話內頁上限 300 MiB。")
                db.execute("INSERT INTO pages VALUES (?, ?, ?, ?)", (book_id, number, kind, data))
        if cover:
            kind, data = read_image(cover, "封面")
            db.execute("""INSERT INTO covers VALUES (?, ?, ?)
                          ON CONFLICT(book_id) DO UPDATE SET format=excluded.format, data=excluded.data""",
                       (book_id, kind, data))
        return {"id": book_id, "series_id": series_id}


@router.get("/books/{book_id}/cover")
def book_cover(book_id: str):
    with database() as db:
        row = db.execute("SELECT format, data FROM covers WHERE book_id = ?", (book_id,)).fetchone()
        if not row:
            raise HTTPException(404, "找不到自訂封面。")
        return Response(row["data"], media_type=FORMATS[row["format"]][1])


@router.post("/translate-title")
async def translate_title(request: Request, title: str = Form(...), lang: str = Form(...), engine: str = Form("claude")):
    with database() as db:
        require_account(db, request, admin=True)
    if not title.strip() or len(title.strip()) > 70 or lang not in LANGUAGES:
        raise HTTPException(400, "請確認漫畫名稱與翻譯語言。")
    if engine not in ("claude", "hymt", "hymt7b"):
        raise HTTPException(400, "不支援此翻譯模型。")
    translated = await request.app.state.translate_title(lang, title.strip(), engine)
    if len(translated) > 70:
        raise HTTPException(502, "漫畫譯名超過 70 個字元。")
    return {"title": translated}


@router.get("/books/{book_id}/pages/{number}")
def page(book_id: str, number: int):
    with database() as db:
        db.execute("BEGIN")
        book, paths = get_book(db, book_id)
        if not 1 <= number <= book["page_count"]:
            raise HTTPException(404, "找不到這一頁。")
        if paths:
            path = paths[number - 1]
            return Response(path.read_bytes(), media_type="image/" + path.suffix[1:])
        row = db.execute("SELECT format, data FROM pages WHERE book_id=? AND number=?",
                         (book_id, number)).fetchone()
        return Response(row["data"], media_type=FORMATS[row["format"]][1])


@router.get("/books/{book_id}/download")
def download(book_id: str, request: Request):
    archive = TemporaryFile()
    try:
        with database() as db:
            db.execute("BEGIN")
            require_account(db, request)
            book, paths = get_book(db, book_id)
            with ZipFile(archive, "w") as zip_file:
                if paths:
                    for number, path in enumerate(paths, 1):
                        zip_file.write(path, f"{number:03}{path.suffix}")
                else:
                    rows = db.execute("SELECT number, format, data FROM pages WHERE book_id=? ORDER BY number", (book_id,))
                    for row in rows:
                        zip_file.writestr(f"{row['number']:03}.{FORMATS[row['format']][0]}", row["data"])
        length = archive.tell()
        archive.seek(0)
    except BaseException:
        archive.close()
        raise

    def chunks():
        with archive:
            yield from iter(lambda: archive.read(128 * 1024), b"")

    filename = " ".join(filter(None, (book["title"], book["chapter"]))) + ".zip"
    return StreamingResponse(chunks(), media_type="application/zip", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
        "Content-Length": str(length),
        "Cache-Control": "private, no-store",
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create a local Cotrans administrator.")
    parser.add_argument("name")
    args = parser.parse_args()
    password = getpass("Admin password: ")
    if password != getpass("Confirm password: "):
        parser.exit(1, "Passwords do not match.\n")
    try:
        name = credentials(args.name, password)
        with database() as db:
            add_account(db, name, password, "admin")
    except HTTPException as error:
        parser.exit(1, error.detail + "\n")
    print(f"Administrator created: {name}")
