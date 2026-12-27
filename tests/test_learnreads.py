"""Automated tests for LearnReads backend, EPUB parser, and API contracts."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db
from app.epub_parser import EPUBParseError, parse_epub_file
from app.main import app


def _make_minimal_epub(path: Path, chapters: list[tuple[str, str]], opf_dir: str = "content/nested") -> Path:
    """Create a valid minimal EPUB with a nested OPF directory for testing."""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr(
            "META-INF/container.xml",
            f"""<?xml version="1.0" encoding="utf-8"?>
            <container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
              <rootfiles>
                <rootfile full-path="{opf_dir}/package.opf" media-type="application/oebps-package+xml"/>
              </rootfiles>
            </container>""",
        )
        manifest_items = []
        spine_items = []
        for idx, (title, body) in enumerate(chapters, 1):
            href = f"ch{idx}.xhtml"
            manifest_items.append(f'<item id="ch{idx}" href="{href}" media-type="application/xhtml+xml"/>')
            spine_items.append(f'<itemref idref="ch{idx}"/>')
            zf.writestr(
                f"{opf_dir}/{href}",
                f"""<?xml version="1.0" encoding="utf-8"?>
                <html xmlns="http://www.w3.org/1999/xhtml">
                  <head><title>{title}</title></head>
                  <body><h2>{title}</h2><p>{body}</p></body>
                </html>""",
            )
        zf.writestr(
            f"{opf_dir}/package.opf",
            f"""<?xml version="1.0" encoding="utf-8"?>
            <package xmlns="http://www.idpf.org/2007/opf" version="3.0">
              <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
                <dc:title>Test Nested Book</dc:title>
                <dc:creator>QA Tester</dc:creator>
                <dc:language>en</dc:language>
              </metadata>
              <manifest>{''.join(manifest_items)}</manifest>
              <spine>{''.join(spine_items)}</spine>
            </package>""",
        )
    return path


def test_parse_nested_epub(tmp_path: Path):
    epub = _make_minimal_epub(
        tmp_path / "nested.epub",
        [
            ("Chapter One", "Alice stepped into the lantern-lit forest and heard a quiet whisper."),
            ("Chapter Two", "The silver key unlocked the ancient door behind the willow tree."),
        ],
        opf_dir="deep/folder/OEBPS",
    )
    book = parse_epub_file(epub)
    assert book.title == "Test Nested Book"
    assert book.author == "QA Tester"
    assert len(book.chapters) == 2
    assert book.chapters[0].title == "Chapter One"
    assert "lantern-lit forest" in book.chapters[0].paragraphs[0]


def test_parse_invalid_epub(tmp_path: Path):
    bad = tmp_path / "broken.epub"
    bad.write_text("this is not a zip archive", encoding="utf-8")
    with pytest.raises(EPUBParseError):
        parse_epub_file(bad)


def test_parse_empty_epub(tmp_path: Path):
    empty = tmp_path / "empty.epub"
    with zipfile.ZipFile(empty, "w"):
        pass
    with pytest.raises(EPUBParseError):
        parse_epub_file(empty)


def test_parse_alice_if_present():
    alice = Path("alice.epub")
    if not alice.exists():
        pytest.skip("alice.epub not present locally")
    book = parse_epub_file(alice)
    assert "Alice" in book.title
    assert len(book.chapters) == 12
    assert "Down the Rabbit-Hole" in book.chapters[0].title
    assert book.cover_bytes is not None and len(book.cover_bytes) > 1000


def test_api_end_to_end(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "test_learnreads.db"
    monkeypatch.setattr(db, "DB_PATH", test_db)
    db.init_db(test_db)

    epub = _make_minimal_epub(
        tmp_path / "api_test.epub",
        [
            ("Morning Mist", "The quiet valley woke beneath soft green pines and gentle rain."),
            ("Evening Harbor", "Later, boats returned to the amber harbor with lanterns glowing."),
        ],
    )

    with TestClient(app) as client:
        # Health endpoint never exposes API key
        health = client.get("/api/health")
        assert health.status_code == 200
        hdata = health.json()
        assert hdata["status"] == "ok"
        assert "api_key" not in str(hdata).lower()

        # Reject non-epub upload
        bad = client.post(
            "/api/books/upload",
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
        assert bad.status_code == 400

        # Upload valid EPUB
        with epub.open("rb") as f:
            up = client.post(
                "/api/books/upload",
                files={"file": ("api_test.epub", f, "application/epub+zip")},
            )
        assert up.status_code == 200
        book_id = up.json()["book"]["id"]

        # Read chapter 0
        ch0 = client.get(f"/api/books/{book_id}/chapters/0")
        assert ch0.status_code == 200
        assert ch0.json()["chapter"]["title"] == "Morning Mist"

        # Save progress at chapter 1 (completing ch 0)
        prog = client.post(
            f"/api/books/{book_id}/progress",
            json={"current_chapter": 1, "current_paragraph": 0, "scroll_ratio": 0.4, "mark_completed": False},
        )
        assert prog.status_code == 200
        assert prog.json()["progress"]["current_chapter"] == 1

        # Spoiler-free recap at chapter 0 must return 0 covered chapters
        recap0 = client.post(f"/api/books/{book_id}/recap", json={"up_to_chapter": 0})
        assert recap0.status_code == 200
        assert recap0.json()["recap"]["covered_chapters"] == []

        # Save & list keepsake
        card = {
            "chapter_index": 0,
            "chapter_title": "Morning Mist",
            "summary_lines": ["The valley wakes beneath green pines."],
            "characters": [],
            "key_events": ["Rain falls softly"],
            "mood": "Calm",
            "theme": "nature",
            "memorable_line": "The quiet valley woke.",
            "source": "fallback",
        }
        sk = client.post(f"/api/books/{book_id}/keepsakes", json=card)
        assert sk.status_code == 200
        assert len(client.get(f"/api/books/{book_id}/keepsakes").json()["keepsakes"]) == 1

        # Notes CRUD
        n_create = client.post(
            f"/api/books/{book_id}/notes",
            json={"chapter_index": 0, "title": "Atmosphere", "content": "Loved the green pines image."},
        )
        assert n_create.status_code == 200
        note_id = n_create.json()["note"]["id"]
        assert len(client.get(f"/api/books/{book_id}/notes").json()["notes"]) == 1

        n_edit = client.put(f"/api/notes/{note_id}", json={"content": "Updated reflection."})
        assert n_edit.status_code == 200
        assert n_edit.json()["note"]["content"] == "Updated reflection."

        n_del = client.delete(f"/api/notes/{note_id}")
        assert n_del.status_code == 200
        assert client.get(f"/api/books/{book_id}/notes").json()["notes"] == []

        # Missing book 404
        assert client.get("/api/books/doesnotexist").status_code == 404

        # Offline fallback analysis works when key is missing
        monkeypatch.setenv("SARVAM_API_KEY", "")
        an = client.post(f"/api/books/{book_id}/chapters/0/analyze?force_refresh=true")
        assert an.status_code == 200
        assert an.json()["analysis"]["source"] == "fallback"
