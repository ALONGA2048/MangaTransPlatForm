"""Check all archive members against the catalog, restore layout, and allowed files."""
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import sqlite3
import sys
import tarfile
import tempfile
from PIL import Image

base = Path(sys.argv[1])
expected = {"workbench.tar.gz": "workbench", "library-data.tar.gz": "library-data",
            "cotrans-update.tar.gz": "cotrans-update"}

def inspect(archive, root):
    entries = archive.getmembers()
    for entry in entries:
        path = PurePosixPath(entry.name)
        assert path.parts and path.parts[0] == root and ".." not in path.parts
        assert entry.isreg() or entry.isdir(), entry.name
        assert not any(p.startswith(".env") or p in {"secrets", "cotrans.env", "sshkey"} for p in path.parts)
        if root != "library-data" and entry.isfile():
            assert path.suffix not in {".sqlite3", ".zip", ".7z", ".gguf"} and "library" not in path.parts
            if path.suffix in {".txt", ".yaml", ".html", ".js", ".py", ".css"}:
                data = archive.extractfile(entry).read()
                assert not re.search(rb"sk-ant-[\w-]{15,}", data), entry.name
                if path.suffix == ".py":
                    compile(data, str(path), "exec")
    return {e.name for e in entries if e.isfile()}

def verify_library(archive):
    catalog = json.load(archive.extractfile("library-data/catalog.json"))
    with tempfile.TemporaryDirectory() as temp:
        target = Path(temp) / "library.sqlite3"
        target.write_bytes(archive.extractfile("library-data/library.sqlite3").read())
        db = sqlite3.connect(target)
        try:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert db.execute("SELECT COUNT(*) FROM books").fetchone()[0] == len(catalog["books"])
            assert db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == catalog["accounts"]
            versions = {}
            for book in catalog["books"]:
                bid = book["id"]
                rows = db.execute("SELECT number,format,data FROM pages WHERE book_id=? ORDER BY number", (bid,))
                page_count = 0
                for num, kind, data in rows:
                    page_count += 1
                    assert page_count == num
                    entry = book["pages"][num-1]
                    assert entry["number"] == num and entry["format"] == kind
                    assert hashlib.sha256(data).hexdigest() == entry["sha256"], (bid, num)
                assert page_count == book["page_count"], bid
                saved = db.execute("SELECT format,data FROM covers WHERE book_id=?", (bid,)).fetchone()
                assert bool(saved) == bool(book["cover"])
                if saved:
                    assert saved[0] == book["cover"]["format"]
                    assert hashlib.sha256(saved[1]).hexdigest() == book["cover"]["sha256"]
                stats = versions.setdefault(book["lang"], {"editions": 0, "pages": 0})
                stats["editions"] += 1
                stats["pages"] += page_count
            return {"languages": versions, "books": len(catalog["books"]),
                    "pages": sum(v["pages"] for v in versions.values()),
                    "covers": sum(bool(b["cover"]) for b in catalog["books"]),
                    "accounts": catalog["accounts"], "sessions": 0}
        finally:
            db.close()

for filename, directory in expected.items():
    with tarfile.open(base / filename, "r:gz") as archive:
        names = inspect(archive, directory)
        if directory == "workbench":
            for f in ("compose.yaml", "Dockerfile", "server/web.py", "server/library.py", "server/desk/home.html",
                      "server/desk/app.js", "server/desk/translator.js", "server/desk/style.css"):
                assert f"{directory}/{f}" in names, f
        elif directory == "library-data":
            summary = verify_library(archive)
            (base / "library-summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
            print(json.dumps(summary))
        else:
            for f in ("compose.yaml", "app/server/main.py", "app/manga_translator/translators/claude_local.py", "app/manga_translator/translators/hymt_local.py"):
                assert f"{directory}/{f}" in names, f
    print(f"OK {filename}")
