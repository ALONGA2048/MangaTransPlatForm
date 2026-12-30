"""Export a consistent, self-contained copy of the books visible through /api/library."""
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import sys

from PIL import Image
from server import library

target = Path(sys.argv[1])
target.mkdir(mode=0o700, parents=False)
dbpath = library.LIBRARY_DATA / "library.sqlite3"
if not dbpath.is_file():
    raise FileNotFoundError("No live SQLite library found")
with sqlite3.connect(dbpath.as_uri() + "?mode=ro", uri=True, timeout=30) as original:
    with sqlite3.connect(target / "library.sqlite3") as snapshot:
        original.backup(snapshot)
        snapshot.row_factory = sqlite3.Row

        cover_ids = {row[0] for row in snapshot.execute("SELECT book_id FROM covers")}
        books = [*library.BUILTINS]
        books += [row[0] for row in snapshot.execute("SELECT id FROM books") if row[0] not in library.BUILTINS]
        catalog = []
        for book_id in books:
            # Reject incomplete built-in volumes rather than packaging a broken edition.
            book, files = library.get_book(snapshot, book_id)
            number_of_pages = book["page_count"]
            series, number = library.chapter_position(snapshot, book_id)
            if files:
                columns = ("id", "title", "chapter", "lang", "genre", "page_count")
                snapshot.execute("INSERT OR REPLACE INTO books VALUES (?, ?, ?, ?, ?, ?)",
                                 [book[k] for k in columns])
                snapshot.execute("INSERT OR REPLACE INTO chapters VALUES (?, ?, ?)", (book_id, series, number))
                snapshot.execute("DELETE FROM pages WHERE book_id=?", (book_id,))
                for i, file in enumerate(files, 1):
                    with Image.open(file) as image:
                        data = file.read_bytes()
                        kind = image.format
                        image.verify()
                    if kind not in library.FORMATS:
                        raise ValueError(f"Unsupported image: {book_id} page {i}")
                    snapshot.execute("INSERT INTO pages VALUES (?, ?, ?, ?)", (book_id, i, kind, data))

            pages = []
            for row in snapshot.execute(
                "SELECT number, format, data FROM pages WHERE book_id=? ORDER BY number", (book_id,)
            ):
                with Image.open(io.BytesIO(row["data"])) as image:
                    if image.format != row["format"]:
                        raise ValueError(f"Media type mismatch: {book_id} #{row['number']}")
                    image.load()
                pages.append({"number": row["number"], "format": row["format"],
                              "sha256": hashlib.sha256(row["data"]).hexdigest()})
            if [p["number"] for p in pages] != list(range(1, number_of_pages + 1)):
                raise ValueError(f"Missing pages: {book_id}")

            cover = None
            if book_id in cover_ids:
                row = snapshot.execute("SELECT format, data FROM covers WHERE book_id=?", (book_id,)).fetchone()
                with Image.open(io.BytesIO(row["data"])) as image:
                    if image.format != row["format"]:
                        raise ValueError(f"Invalid cover: {book_id}")
                    image.load()
                cover = {"format": row["format"], "sha256": hashlib.sha256(row["data"]).hexdigest()}
            catalog.append({**book, "series_id": series, "chapter_number": number, "pages": pages, "cover": cover})

        snapshot.execute("DELETE FROM sessions")
        snapshot.commit()
        snapshot.execute("VACUUM")
        if snapshot.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite integrity check failed")
        account_count = snapshot.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
        (target / "catalog.json").write_text(
            json.dumps({"books": catalog, "accounts": account_count}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
print(f"{len(catalog)} editions, {sum(b['page_count'] for b in catalog)} pages, "
      f"{sum(b['cover'] is not None for b in catalog)} covers, {account_count} accounts")
