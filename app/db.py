"""Lightweight SQLite persistence layer for LearnReads."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from app.config import DB_PATH


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_db_path() -> Path:
    return DB_PATH


@contextmanager
def get_conn(db_path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Optional[Path] = None) -> None:
    """Create tables if they do not already exist."""
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS books (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                author TEXT NOT NULL DEFAULT 'Unknown Author',
                language TEXT NOT NULL DEFAULT 'en',
                identifier TEXT,
                filename TEXT NOT NULL,
                cover_path TEXT,
                total_chapters INTEGER NOT NULL DEFAULT 0,
                total_words INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chapters (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                book_id TEXT NOT NULL,
                chapter_index INTEGER NOT NULL,
                title TEXT NOT NULL,
                paragraphs_json TEXT NOT NULL,
                word_count INTEGER NOT NULL DEFAULT 0,
                char_count INTEGER NOT NULL DEFAULT 0,
                source_href TEXT,
                UNIQUE(book_id, chapter_index),
                FOREIGN KEY(book_id) REFERENCES books(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS reading_progress (
                book_id TEXT PRIMARY KEY,
                current_chapter INTEGER NOT NULL DEFAULT 0,
                current_paragraph INTEGER NOT NULL DEFAULT 0,
                scroll_ratio REAL NOT NULL DEFAULT 0.0,
                completed_chapters_json TEXT NOT NULL DEFAULT '[]',
                reading_history_json TEXT NOT NULL DEFAULT '[]',
                last_read_at TEXT NOT NULL,
                FOREIGN KEY(book_id) REFERENCES books(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS ai_cache (
                cache_key TEXT PRIMARY KEY,
                book_id TEXT,
                chapter_index INTEGER,
                kind TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS keepsakes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                book_id TEXT NOT NULL,
                chapter_index INTEGER NOT NULL,
                card_json TEXT NOT NULL,
                saved_at TEXT NOT NULL,
                UNIQUE(book_id, chapter_index),
                FOREIGN KEY(book_id) REFERENCES books(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                book_id TEXT NOT NULL,
                chapter_index INTEGER NOT NULL DEFAULT 0,
                paragraph_index INTEGER,
                title TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL,
                color TEXT NOT NULL DEFAULT 'cream',
                pos_x INTEGER,
                pos_y INTEGER,
                width INTEGER,
                height INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(book_id) REFERENCES books(id) ON DELETE CASCADE
            );
            """
        )


def save_book(
    book_id: str,
    title: str,
    author: str,
    language: str,
    identifier: Optional[str],
    filename: str,
    cover_path: Optional[str],
    chapters: List[Dict[str, Any]],
) -> Dict[str, Any]:
    now = _utc_now()
    total_words = sum(ch.get("word_count", 0) for ch in chapters)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO books (id, title, author, language, identifier, filename, cover_path, total_chapters, total_words, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (book_id, title, author, language, identifier, filename, cover_path, len(chapters), total_words, now),
        )
        for idx, ch in enumerate(chapters):
            paragraphs = ch["paragraphs"]
            conn.execute(
                """
                INSERT INTO chapters (book_id, chapter_index, title, paragraphs_json, word_count, char_count, source_href)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    book_id,
                    idx,
                    ch["title"],
                    json.dumps(paragraphs, ensure_ascii=False),
                    ch["word_count"],
                    ch["char_count"],
                    ch.get("source_href"),
                ),
            )
        conn.execute(
            """
            INSERT INTO reading_progress (book_id, current_chapter, current_paragraph, scroll_ratio, completed_chapters_json, reading_history_json, last_read_at)
            VALUES (?, 0, 0, 0.0, '[]', '[]', ?)
            """,
            (book_id, now),
        )
    return get_book_summary(book_id) or {}


def list_books() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT b.*, p.current_chapter, p.current_paragraph, p.scroll_ratio,
                   p.completed_chapters_json, p.last_read_at,
                   (SELECT COUNT(*) FROM keepsakes k WHERE k.book_id = b.id) AS keepsake_count,
                   (SELECT COUNT(*) FROM notes n WHERE n.book_id = b.id) AS note_count
            FROM books b
            LEFT JOIN reading_progress p ON p.book_id = b.id
            ORDER BY COALESCE(p.last_read_at, b.created_at) DESC
            """
        ).fetchall()
    return [_format_book_row(row) for row in rows]


def _format_book_row(row: sqlite3.Row) -> Dict[str, Any]:
    completed = json.loads(row["completed_chapters_json"] or "[]")
    total_chapters = row["total_chapters"] or 0
    progress_pct = 0
    if total_chapters > 0:
        current = row["current_chapter"] or 0
        ratio = row["scroll_ratio"] or 0.0
        effective = max(len(completed), min(total_chapters, current + ratio))
        progress_pct = min(100, round((effective / total_chapters) * 100))
    return {
        "id": row["id"],
        "title": row["title"],
        "author": row["author"],
        "language": row["language"],
        "identifier": row["identifier"],
        "filename": row["filename"],
        "has_cover": bool(row["cover_path"]),
        "total_chapters": total_chapters,
        "total_words": row["total_words"],
        "current_chapter": row["current_chapter"] or 0,
        "current_paragraph": row["current_paragraph"] or 0,
        "scroll_ratio": row["scroll_ratio"] or 0.0,
        "completed_chapters": completed,
        "progress_percent": progress_pct,
        "keepsake_count": row["keepsake_count"] if "keepsake_count" in row.keys() else 0,
        "note_count": row["note_count"] if "note_count" in row.keys() else 0,
        "last_read_at": row["last_read_at"] or row["created_at"],
        "created_at": row["created_at"],
    }


def get_book_summary(book_id: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT b.*, p.current_chapter, p.current_paragraph, p.scroll_ratio,
                   p.completed_chapters_json, p.reading_history_json, p.last_read_at,
                   (SELECT COUNT(*) FROM keepsakes k WHERE k.book_id = b.id) AS keepsake_count,
                   (SELECT COUNT(*) FROM notes n WHERE n.book_id = b.id) AS note_count
            FROM books b
            LEFT JOIN reading_progress p ON p.book_id = b.id
            WHERE b.id = ?
            """,
            (book_id,),
        ).fetchone()
    if not row:
        return None
    data = _format_book_row(row)
    data["cover_path"] = row["cover_path"]
    data["reading_history"] = json.loads(row["reading_history_json"] or "[]")
    return data


def get_book_chapters_meta(book_id: str) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT chapter_index, title, word_count, char_count
            FROM chapters
            WHERE book_id = ?
            ORDER BY chapter_index ASC
            """,
            (book_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_chapter(book_id: str, chapter_index: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT chapter_index, title, paragraphs_json, word_count, char_count, source_href
            FROM chapters
            WHERE book_id = ? AND chapter_index = ?
            """,
            (book_id, chapter_index),
        ).fetchone()
    if not row:
        return None
    return {
        "chapter_index": row["chapter_index"],
        "title": row["title"],
        "paragraphs": json.loads(row["paragraphs_json"]),
        "word_count": row["word_count"],
        "char_count": row["char_count"],
        "source_href": row["source_href"],
    }


def delete_book(book_id: str) -> Optional[str]:
    with get_conn() as conn:
        row = conn.execute("SELECT cover_path FROM books WHERE id = ?", (book_id,)).fetchone()
        if not row:
            return None
        cover_path = row["cover_path"]
        conn.execute("DELETE FROM ai_cache WHERE book_id = ?", (book_id,))
        conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
    return cover_path


def update_progress(
    book_id: str,
    current_chapter: int,
    current_paragraph: int,
    scroll_ratio: float,
    mark_completed: bool,
    chapter_title: str = "",
) -> Dict[str, Any]:
    now = _utc_now()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT completed_chapters_json, reading_history_json FROM reading_progress WHERE book_id = ?",
            (book_id,),
        ).fetchone()
        completed = json.loads(row["completed_chapters_json"]) if row else []
        history = json.loads(row["reading_history_json"]) if row else []

        if mark_completed and current_chapter not in completed:
            completed.append(current_chapter)
            completed.sort()

        if chapter_title:
            if not history or history[-1].get("chapter_index") != current_chapter:
                history.append(
                    {
                        "chapter_index": current_chapter,
                        "title": chapter_title,
                        "timestamp": now,
                        "completed": mark_completed,
                    }
                )
            else:
                history[-1]["timestamp"] = now
                if mark_completed:
                    history[-1]["completed"] = True
            history = history[-30:]

        conn.execute(
            """
            INSERT INTO reading_progress (book_id, current_chapter, current_paragraph, scroll_ratio, completed_chapters_json, reading_history_json, last_read_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(book_id) DO UPDATE SET
                current_chapter = excluded.current_chapter,
                current_paragraph = excluded.current_paragraph,
                scroll_ratio = excluded.scroll_ratio,
                completed_chapters_json = excluded.completed_chapters_json,
                reading_history_json = excluded.reading_history_json,
                last_read_at = excluded.last_read_at
            """,
            (
                book_id,
                current_chapter,
                current_paragraph,
                max(0.0, min(1.0, scroll_ratio)),
                json.dumps(completed),
                json.dumps(history, ensure_ascii=False),
                now,
            ),
        )
    return get_book_summary(book_id) or {}


def get_cached_ai(cache_key: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT payload_json FROM ai_cache WHERE cache_key = ?",
            (cache_key,),
        ).fetchone()
    if not row:
        return None
    return json.loads(row["payload_json"])


def set_cached_ai(
    cache_key: str,
    kind: str,
    payload: Dict[str, Any],
    book_id: Optional[str] = None,
    chapter_index: Optional[int] = None,
) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO ai_cache (cache_key, book_id, chapter_index, kind, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                payload_json = excluded.payload_json,
                created_at = excluded.created_at
            """,
            (cache_key, book_id, chapter_index, kind, json.dumps(payload, ensure_ascii=False), _utc_now()),
        )


def save_keepsake(book_id: str, chapter_index: int, card: Dict[str, Any]) -> Dict[str, Any]:
    now = _utc_now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO keepsakes (book_id, chapter_index, card_json, saved_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(book_id, chapter_index) DO UPDATE SET
                card_json = excluded.card_json,
                saved_at = excluded.saved_at
            """,
            (book_id, chapter_index, json.dumps(card, ensure_ascii=False), now),
        )
    return {"book_id": book_id, "chapter_index": chapter_index, "card": card, "saved_at": now}


def list_keepsakes(book_id: str) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT chapter_index, card_json, saved_at
            FROM keepsakes
            WHERE book_id = ?
            ORDER BY chapter_index ASC
            """,
            (book_id,),
        ).fetchall()
    return [
        {
            "chapter_index": row["chapter_index"],
            "card": json.loads(row["card_json"]),
            "saved_at": row["saved_at"],
        }
        for row in rows
    ]


def delete_keepsake(book_id: str, chapter_index: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM keepsakes WHERE book_id = ? AND chapter_index = ?",
            (book_id, chapter_index),
        )
    return cur.rowcount > 0


def list_notes(book_id: str) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM notes
            WHERE book_id = ?
            ORDER BY updated_at DESC, id DESC
            """,
            (book_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def create_note(book_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    now = _utc_now()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO notes (book_id, chapter_index, paragraph_index, title, content, color, pos_x, pos_y, width, height, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                book_id,
                payload["chapter_index"],
                payload.get("paragraph_index"),
                payload.get("title", ""),
                payload["content"],
                payload.get("color", "cream"),
                payload.get("pos_x"),
                payload.get("pos_y"),
                payload.get("width"),
                payload.get("height"),
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM notes WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def update_note(note_id: int, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    allowed = {"title", "content", "color", "chapter_index", "paragraph_index", "pos_x", "pos_y", "width", "height"}
    fields = {k: v for k, v in updates.items() if k in allowed and v is not None}
    if not fields:
        with get_conn() as conn:
            row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        return dict(row) if row else None

    fields["updated_at"] = _utc_now()
    set_clause = ", ".join(f"{k} = ?" for k in fields.keys())
    values = list(fields.values()) + [note_id]
    with get_conn() as conn:
        cur = conn.execute(f"UPDATE notes SET {set_clause} WHERE id = ?", values)
        if cur.rowcount == 0:
            return None
        row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    return dict(row)


def delete_note(note_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
    return cur.rowcount > 0
