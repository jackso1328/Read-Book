"""Robust, security-hardened EPUB parser using Python standard library.

Handles:
- META-INF/container.xml discovery (including nested OPF folders)
- URL-encoded manifest hrefs and POSIX relative archive paths
- Spine reading order preservation
- TOC title resolution from EPUB 3 nav or EPUB 2 NCX
- Cover image extraction
- Zip-slip & zip-bomb protections
- Clean paragraph extraction without mutating book text
"""

from __future__ import annotations

import html
import posixpath
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.config import (
    MAX_EXTRACTED_ENTRY_BYTES,
    MAX_TOTAL_EXTRACTED_BYTES,
    MAX_ZIP_ENTRIES,
)


class EPUBParseError(ValueError):
    """Raised when an uploaded file is not a valid or readable EPUB."""


@dataclass
class ParsedChapter:
    title: str
    paragraphs: List[str]
    word_count: int
    char_count: int
    source_href: str


@dataclass
class ParsedBook:
    title: str
    author: str
    language: str
    identifier: Optional[str]
    chapters: List[ParsedChapter] = field(default_factory=list)
    cover_bytes: Optional[bytes] = None
    cover_ext: str = ".jpg"


_NAMESPACES = {
    "container": "urn:oasis:names:tc:opendocument:xmlns:container",
    "opf": "http://www.idpf.org/2007/opf",
    "dc": "http://purl.org/dc/elements/1.1/",
    "xhtml": "http://www.w3.org/1999/xhtml",
    "ncx": "http://www.daisy.org/z3986/2005/ncx/",
}

_SKIP_TAGS = {"script", "style", "head", "nav", "noscript", "svg"}
_HEADING_TAGS = {"h1", "h2", "h3"}
_BLOCK_TAGS = {"p", "blockquote", "li", "pre", "h4"}


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _safe_archive_path(base_dir: str, href: str) -> str:
    """Resolve a manifest href relative to the OPF folder while preventing traversal."""
    clean_href = urllib.parse.unquote(href.split("#", 1)[0]).replace("\\", "/")
    if clean_href.startswith("/") or ".." in clean_href.split("/"):
        joined = posixpath.normpath(posixpath.join(base_dir, clean_href.lstrip("/")))
    else:
        joined = posixpath.normpath(posixpath.join(base_dir, clean_href))
    if joined.startswith("../") or joined == "..":
        raise EPUBParseError(f"Unsafe archive path detected in EPUB: {href}")
    return joined


def _read_zip_member(zf: zipfile.ZipFile, member_map: Dict[str, str], path: str) -> Optional[bytes]:
    """Read a zip entry safely with case-insensitive fallback and size caps."""
    key = path.lstrip("/")
    actual_name = member_map.get(key) or member_map.get(key.lower())
    if not actual_name:
        return None
    info = zf.getinfo(actual_name)
    if info.file_size > MAX_EXTRACTED_ENTRY_BYTES:
        raise EPUBParseError(f"EPUB entry exceeds size safety limit: {actual_name}")
    return zf.read(actual_name)


class _ChapterHTMLParser(HTMLParser):
    """Lightweight HTML/XHTML extractor preserving original paragraph text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.in_heading = False
        self.heading_buf: List[str] = []
        self.headings: List[str] = []
        self.in_block = False
        self.block_buf: List[str] = []
        self.paragraphs: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self.skip_depth += 1
            return
        if self.skip_depth > 0:
            return
        if tag in _HEADING_TAGS:
            self.in_heading = True
            self.heading_buf = []
        elif tag in _BLOCK_TAGS:
            if self.in_block:
                self._flush_block()
            self.in_block = True
            self.block_buf = []
        elif tag == "br" and self.in_block:
            self.block_buf.append(" ")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS and self.skip_depth > 0:
            self.skip_depth -= 1
            return
        if self.skip_depth > 0:
            return
        if tag in _HEADING_TAGS and self.in_heading:
            text = _normalize_whitespace("".join(self.heading_buf))
            if text:
                self.headings.append(text)
            self.in_heading = False
            self.heading_buf = []
        elif tag in _BLOCK_TAGS and self.in_block:
            self._flush_block()

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0:
            return
        if self.in_heading:
            self.heading_buf.append(data)
        elif self.in_block:
            self.block_buf.append(data)

    def _flush_block(self) -> None:
        text = _normalize_whitespace("".join(self.block_buf))
        if text:
            self.paragraphs.append(text)
        self.in_block = False
        self.block_buf = []

    def finalize(self) -> Tuple[List[str], List[str]]:
        if self.in_block:
            self._flush_block()
        return self.headings, self.paragraphs


def _extract_toc_titles(
    zf: zipfile.ZipFile,
    member_map: Dict[str, str],
    opf_dir: str,
    manifest: Dict[str, Dict[str, str]],
) -> Dict[str, str]:
    """Build a map of normalized chapter archive path -> TOC label."""
    titles: Dict[str, str] = {}

    # Prefer EPUB 3 nav document
    for item in manifest.values():
        props = item.get("properties", "")
        if "nav" in props.split():
            try:
                nav_path = _safe_archive_path(opf_dir, item["href"])
                raw = _read_zip_member(zf, member_map, nav_path)
                if raw:
                    nav_dir = posixpath.dirname(nav_path)
                    root = ET.fromstring(raw)
                    for a in root.findall(".//{http://www.w3.org/1999/xhtml}a"):
                        href = a.get("href")
                        label = _normalize_whitespace("".join(a.itertext()))
                        if href and label:
                            target = _safe_archive_path(nav_dir, href)
                            titles.setdefault(target.lower(), label)
            except (ET.ParseError, EPUBParseError):
                pass

    # Fallback / supplement with EPUB 2 NCX
    for item in manifest.values():
        if item.get("media-type") == "application/x-dtbncx+xml" or item.get("href", "").lower().endswith(".ncx"):
            try:
                ncx_path = _safe_archive_path(opf_dir, item["href"])
                raw = _read_zip_member(zf, member_map, ncx_path)
                if raw:
                    ncx_dir = posixpath.dirname(ncx_path)
                    root = ET.fromstring(raw)
                    for np in root.findall(".//ncx:navPoint", _NAMESPACES):
                        label_el = np.find("ncx:navLabel/ncx:text", _NAMESPACES)
                        content_el = np.find("ncx:content", _NAMESPACES)
                        if label_el is not None and content_el is not None:
                            label = _normalize_whitespace(label_el.text or "")
                            src = content_el.get("src", "")
                            if label and src:
                                target = _safe_archive_path(ncx_dir, src)
                                titles.setdefault(target.lower(), label)
            except (ET.ParseError, EPUBParseError):
                pass

    return titles


def _find_opf_path(zf: zipfile.ZipFile, member_map: Dict[str, str]) -> str:
    """Locate the package OPF file via META-INF/container.xml with safe fallback."""
    container_bytes = _read_zip_member(zf, member_map, "META-INF/container.xml")
    if container_bytes:
        try:
            root = ET.fromstring(container_bytes)
            rootfile = root.find(".//container:rootfile", _NAMESPACES)
            if rootfile is None:
                # Try namespace-agnostic search
                for el in root.iter():
                    if el.tag.endswith("rootfile") and el.get("full-path"):
                        return el.get("full-path", "").replace("\\", "/").lstrip("/")
            else:
                full_path = rootfile.get("full-path", "").replace("\\", "/").lstrip("/")
                if full_path:
                    return full_path
        except ET.ParseError:
            pass

    for name in zf.namelist():
        if name.lower().endswith(".opf"):
            return name.replace("\\", "/").lstrip("/")
    raise EPUBParseError("Could not find package OPF file inside EPUB.")


def _extract_cover(
    zf: zipfile.ZipFile,
    member_map: Dict[str, str],
    opf_root: ET.Element,
    opf_dir: str,
    manifest: Dict[str, Dict[str, str]],
) -> Tuple[Optional[bytes], str]:
    cover_item: Optional[Dict[str, str]] = None

    # EPUB 3 cover-image property
    for item in manifest.values():
        if "cover-image" in item.get("properties", "").split():
            cover_item = item
            break

    # EPUB 2 meta name="cover"
    if cover_item is None:
        for meta in opf_root.findall(".//opf:meta", _NAMESPACES):
            if meta.get("name") == "cover" and meta.get("content") in manifest:
                cover_item = manifest[meta["content"]]
                break

    # Heuristic fallback
    if cover_item is None:
        for item in manifest.values():
            if item.get("media-type", "").startswith("image/") and "cover" in item.get("href", "").lower():
                cover_item = item
                break

    if not cover_item:
        return None, ".jpg"

    try:
        path = _safe_archive_path(opf_dir, cover_item["href"])
        data = _read_zip_member(zf, member_map, path)
        if data:
            ext = posixpath.splitext(path)[1].lower()
            if ext not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
                ext = ".jpg"
            return data, ext
    except EPUBParseError:
        return None, ".jpg"
    return None, ".jpg"


def _is_boilerplate_chapter(title: str, paragraphs: List[str], href: str) -> bool:
    """Filter out Project Gutenberg license headers/footers and empty cover wrappers."""
    low_title = title.lower()
    low_href = href.lower()
    joined = " ".join(paragraphs).lower()
    if "cover" in low_href and len(joined) < 120:
        return True
    if ("the project gutenberg ebook" in low_title or "start of the project gutenberg" in joined) and len(paragraphs) < 15:
        return True
    if "full project gutenberg" in low_title or "project gutenberg™ license" in low_title:
        return True
    if "end of the project gutenberg" in joined and "chapter" not in low_title:
        return True
    if len(joined) < 25 and not title:
        return True
    return False


def parse_epub_file(epub_path: Path | str) -> ParsedBook:
    """Parse an EPUB file from disk and return structured metadata and chapters."""
    path = Path(epub_path)
    if not path.exists() or path.stat().st_size == 0:
        raise EPUBParseError("EPUB file is missing or empty.")

    try:
        zf = zipfile.ZipFile(path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise EPUBParseError("Invalid EPUB archive. Please upload a valid .epub file.") from exc

    with zf:
        infos = zf.infolist()
        if not infos:
            raise EPUBParseError("EPUB archive is empty.")
        if len(infos) > MAX_ZIP_ENTRIES:
            raise EPUBParseError("EPUB archive contains too many entries.")
        total_size = sum(info.file_size for info in infos)
        if total_size > MAX_TOTAL_EXTRACTED_BYTES:
            raise EPUBParseError("EPUB extracted content exceeds safety limit.")

        # Map exact and lower-case normalized paths
        member_map: Dict[str, str] = {}
        for info in infos:
            norm = info.filename.replace("\\", "/").lstrip("/")
            member_map[norm] = info.filename
            member_map.setdefault(norm.lower(), info.filename)

        opf_path = _find_opf_path(zf, member_map)
        opf_bytes = _read_zip_member(zf, member_map, opf_path)
        if not opf_bytes:
            raise EPUBParseError(f"OPF package file not found in archive: {opf_path}")

        try:
            opf_root = ET.fromstring(opf_bytes)
        except ET.ParseError as exc:
            raise EPUBParseError("Malformed OPF metadata inside EPUB.") from exc

        opf_dir = posixpath.dirname(opf_path)

        # Metadata extraction
        def _dc(tag: str) -> Optional[str]:
            el = opf_root.find(f".//dc:{tag}", _NAMESPACES)
            if el is not None and el.text:
                return _normalize_whitespace(el.text)
            return None

        book_title = _dc("title") or path.stem.replace("_", " ").title()
        book_author = _dc("creator") or "Unknown Author"
        book_lang = _dc("language") or "en"
        book_id = _dc("identifier")

        # Manifest mapping
        manifest: Dict[str, Dict[str, str]] = {}
        for item in opf_root.findall(".//opf:manifest/opf:item", _NAMESPACES):
            item_id = item.get("id")
            href = item.get("href")
            if item_id and href:
                manifest[item_id] = {
                    "href": href,
                    "media-type": item.get("media-type", ""),
                    "properties": item.get("properties", ""),
                }

        spine_refs = opf_root.findall(".//opf:spine/opf:itemref", _NAMESPACES)
        if not spine_refs:
            raise EPUBParseError("EPUB spine is empty; no reading order found.")

        toc_titles = _extract_toc_titles(zf, member_map, opf_dir, manifest)
        cover_bytes, cover_ext = _extract_cover(zf, member_map, opf_root, opf_dir, manifest)

        chapters: List[ParsedChapter] = []
        raw_fallback_chapters: List[ParsedChapter] = []

        for ref in spine_refs:
            idref = ref.get("idref")
            if not idref or idref not in manifest:
                continue
            item = manifest[idref]
            media_type = item.get("media-type", "").lower()
            href = item["href"]
            if media_type and not any(t in media_type for t in ("xhtml", "html", "xml")):
                continue
            if href.lower().endswith((".css", ".js", ".jpg", ".jpeg", ".png", ".svg", ".ncx", ".opf")):
                continue

            chapter_path = _safe_archive_path(opf_dir, href)
            raw_bytes = _read_zip_member(zf, member_map, chapter_path)
            if not raw_bytes:
                continue

            text_content = raw_bytes.decode("utf-8", errors="replace")
            parser = _ChapterHTMLParser()
            parser.feed(text_content)
            headings, paragraphs = parser.finalize()

            if not paragraphs:
                continue

            # Resolve chapter title cleanly
            toc_title = toc_titles.get(chapter_path.lower())
            heading_title = " — ".join(headings[:2]) if len(headings) >= 2 and len(" ".join(headings[:2])) <= 90 else (headings[0] if headings else "")
            resolved_title = heading_title or toc_title or f"Section {len(chapters) + 1}"

            word_count = sum(len(p.split()) for p in paragraphs)
            char_count = sum(len(p) for p in paragraphs)
            parsed_ch = ParsedChapter(
                title=resolved_title[:180],
                paragraphs=paragraphs,
                word_count=word_count,
                char_count=char_count,
                source_href=chapter_path,
            )
            raw_fallback_chapters.append(parsed_ch)

            if not _is_boilerplate_chapter(resolved_title, paragraphs, chapter_path):
                chapters.append(parsed_ch)

        if not chapters:
            chapters = raw_fallback_chapters

        if not chapters:
            raise EPUBParseError("This EPUB contains no readable text chapters.")

        return ParsedBook(
            title=book_title,
            author=book_author,
            language=book_lang,
            identifier=book_id,
            chapters=chapters,
            cover_bytes=cover_bytes,
            cover_ext=cover_ext,
        )
