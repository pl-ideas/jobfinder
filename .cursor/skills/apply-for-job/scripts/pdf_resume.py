"""Deterministic, single-column resume PDF writer.

The generator uses the standard Helvetica fonts built into PDF readers.
It does not embed images, draw skill bars, or use more than one text column.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


class PdfValidationError(Exception):
    """The generated PDF failed a local structural or content check."""


PAGE_WIDTH = 612
PAGE_HEIGHT = 792
MARGIN_X = 54
MARGIN_TOP = 54
MARGIN_BOTTOM = 54
BODY_SIZE = 10.5
NAME_SIZE = 16
SECTION_SIZE = 12
SUBSECTION_SIZE = 11
LEADING = 13

_NARROW = set("ijlI.,:;'`|!()[]{} ")
_WIDE = set("mwMW@%&")


def _char_width(char: str, size: float) -> float:
    if char in _NARROW:
        return size * 0.32
    if char in _WIDE:
        return size * 0.78
    if char.isupper():
        return size * 0.64
    return size * 0.50


def _text_width(text: str, size: float) -> float:
    return sum(_char_width(char, size) for char in text)


def _wrap(text: str, size: float, width: float) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if _text_width(candidate, size) <= width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _pdf_literal(text: str) -> str:
    encoded = text.encode("cp1252", errors="replace")
    escaped = []
    for byte in encoded:
        char = bytes([byte]).decode("latin-1")
        if char in "\\()":
            escaped.append("\\" + char)
        elif byte < 32 or byte > 126:
            escaped.append(f"\\{byte:03o}")
        else:
            escaped.append(char)
    return "(" + "".join(escaped) + ")"


@dataclass
class _Line:
    text: str
    font: str
    size: float
    indent: float
    space_before: float
    keep_with_next: bool = False


def _clean_inline(text: str) -> str:
    text = text.replace("**", "").replace("`", "")
    text = text.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip()


def _markdown_lines(markdown: str) -> list[_Line]:
    lines: list[_Line] = []
    first_heading = True
    previous_blank = True
    for raw in markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        stripped = raw.strip()
        if not stripped or stripped in {"---", "***"}:
            previous_blank = True
            continue
        if stripped.startswith("### "):
            lines.append(
                _Line(_clean_inline(stripped[4:]), "F2", SUBSECTION_SIZE, 0, 6, True)
            )
        elif stripped.startswith("## "):
            lines.append(
                _Line(_clean_inline(stripped[3:]), "F2", SUBSECTION_SIZE, 0, 7, True)
            )
        elif stripped.startswith("# "):
            size = NAME_SIZE if first_heading else SECTION_SIZE
            space = 0 if first_heading else 10
            lines.append(_Line(_clean_inline(stripped[2:]), "F2", size, 0, space, True))
            first_heading = False
        elif stripped.startswith("* ") or stripped.startswith("- "):
            lines.append(
                _Line(_clean_inline(stripped[2:]), "F1", BODY_SIZE, 14, 1, False)
            )
        else:
            space = 6 if previous_blank else 1
            lines.append(_Line(_clean_inline(stripped), "F1", BODY_SIZE, 0, space, False))
        previous_blank = False
    if not lines:
        raise PdfValidationError("The resume markdown has no renderable text.")
    return lines


def _line_height(line: _Line, content_width: float) -> int:
    available = content_width - line.indent - (16 if line.indent else 0)
    wrapped = _wrap(line.text, line.size, available)
    if not wrapped:
        return 0
    return int(line.space_before + (len(wrapped) * LEADING))


def _keep_with_next_height(source: list[_Line], index: int, content_width: float) -> int:
    """Keep a heading with its title, dates, and first bullet."""
    if not source[index].keep_with_next:
        return 0
    total = 0
    for follower in source[index + 1:index + 8]:
        total += _line_height(follower, content_width)
        if follower.indent > 0:
            break
    usable = PAGE_HEIGHT - MARGIN_TOP - MARGIN_BOTTOM
    return min(total, int(usable * 0.45))


def _layout(markdown: str) -> list[list[str]]:
    content_width = PAGE_WIDTH - (MARGIN_X * 2)
    pages: list[list[str]] = []
    commands: list[str] = []
    y = PAGE_HEIGHT - MARGIN_TOP

    def new_page() -> None:
        nonlocal commands, y
        if commands:
            pages.append(commands)
        commands = []
        y = PAGE_HEIGHT - MARGIN_TOP

    source = _markdown_lines(markdown)
    for index, line in enumerate(source):
        available = content_width - line.indent - (16 if line.indent else 0)
        wrapped = _wrap(line.text, line.size, available)
        if not wrapped:
            continue
        block_height = line.space_before + (len(wrapped) * LEADING)
        reserve = _keep_with_next_height(source, index, content_width)
        if commands and y - block_height - reserve < MARGIN_BOTTOM:
            new_page()
        y -= line.space_before
        bullet = line.indent > 0
        for part_index, part in enumerate(wrapped):
            y -= LEADING
            if y < MARGIN_BOTTOM:
                new_page()
                y -= LEADING
            text = f"\u2022 {part}" if bullet and part_index == 0 else part
            indent = line.indent if not (bullet and part_index > 0) else line.indent + 12
            x = MARGIN_X + indent
            commands.append(
                f"BT /{line.font} {line.size:.2f} Tf {x:.2f} {y:.2f} Td {_pdf_literal(text)} Tj ET"
            )
    if commands:
        pages.append(commands)
    if not pages:
        raise PdfValidationError("The resume PDF produced no pages.")
    return pages


def _page_stream(commands: list[str], page_number: int, page_count: int) -> str:
    footer = (
        f"BT /F1 9 Tf {(PAGE_WIDTH / 2) - 30:.2f} 28 Td "
        f"{_pdf_literal(f'{page_number} of {page_count}')} Tj ET"
    )
    return "\n".join(commands + [footer])


def render_resume_pdf(markdown: str) -> bytes:
    """Return a text-selectable PDF for the resume markdown."""
    pages = _layout(markdown)
    streams = [
        _page_stream(commands, index + 1, len(pages))
        for index, commands in enumerate(pages)
    ]
    return _assemble(streams)


def _assemble(streams: list[str]) -> bytes:
    if any(not stream.strip() for stream in streams):
        raise PdfValidationError("Refusing to write a blank PDF page.")
    objects: list[bytes | None] = [None]
    objects.append(b"")  # catalog, filled after page ids are known
    objects.append(b"")  # pages
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    )
    page_ids: list[int] = []
    for stream in streams:
        page_ids.append(len(objects))
        objects.append(b"")
        encoded = stream.encode("latin-1", errors="replace")
        content = (
            f"<< /Length {len(encoded)} >>\nstream\n".encode("ascii")
            + encoded
            + b"\nendstream"
        )
        objects.append(content)
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[2] = f"<< /Type /Pages /Count {len(page_ids)} /Kids [{kids}] >>".encode("ascii")
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    for index, page_id in enumerate(page_ids):
        content_id = page_id + 1
        objects[page_id] = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            + f"/Contents {content_id} 0 R >>".encode("ascii")
        )
    chunks = [b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"]
    offsets = [0]
    for number, body in enumerate(objects[1:], start=1):
        offsets.append(sum(len(chunk) for chunk in chunks))
        chunks.append(f"{number} 0 obj\n".encode("ascii"))
        chunks.append(body if body is not None else b"")
        chunks.append(b"\nendobj\n")
    xref_at = sum(len(chunk) for chunk in chunks)
    size = len(objects)
    xref = [f"xref\n0 {size}\n".encode("ascii"), b"0000000000 65535 f \n"]
    for offset in offsets[1:]:
        xref.append(f"{offset:010d} 00000 n \n".encode("ascii"))
    chunks.extend(xref)
    chunks.append(
        f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode("ascii")
    )
    return b"".join(chunks)


def _unescape_literal(raw: str) -> bytes:
    output = bytearray()
    index = 0
    while index < len(raw):
        char = raw[index]
        if char != "\\" or index + 1 >= len(raw):
            output.append(ord(char))
            index += 1
            continue
        nxt = raw[index + 1]
        if nxt in "nrtbf":
            output.append({"n": 10, "r": 13, "t": 9, "b": 8, "f": 12}[nxt])
            index += 2
            continue
        if nxt in "\\()":
            output.append(ord(nxt))
            index += 2
            continue
        if nxt.isdigit():
            octal = nxt
            index += 2
            for _ in range(2):
                if index < len(raw) and raw[index].isdigit():
                    octal += raw[index]
                    index += 1
                else:
                    break
            output.append(int(octal, 8) & 0xFF)
            continue
        output.append(ord(nxt))
        index += 2
    return bytes(output)


def extract_pdf_pages(data: bytes) -> list[str]:
    """Extract text operators from a PDF produced by this generator."""
    if not data.startswith(b"%PDF-"):
        raise PdfValidationError("The file is not a PDF.")
    pages: list[str] = []
    for match in re.finditer(rb"stream\n(.*?)\nendstream", data, re.DOTALL):
        stream = match.group(1).decode("latin-1", errors="replace")
        parts: list[str] = []
        for literal in re.finditer(r"\(((?:\\.|[^\\)])*)\)\s*Tj", stream):
            decoded = _unescape_literal(literal.group(1)).decode("cp1252", errors="replace")
            parts.append(decoded)
        pages.append("\n".join(parts))
    if not pages:
        raise PdfValidationError("The PDF has no extractable text.")
    return pages


def _source_words(markdown: str) -> list[str]:
    plain = re.sub(r"^#{1,3}\s+", "", markdown, flags=re.MULTILINE)
    plain = plain.replace("* ", " ").replace("- ", " ")
    plain = plain.replace("**", "").replace("`", "")
    return re.findall(r"[A-Za-z0-9]+(?:[./+#][A-Za-z0-9]+)*", plain)


def _word_tokens(text: str) -> list[str]:
    return [word.casefold() for word in re.findall(r"[A-Za-z0-9]+(?:[./+#][A-Za-z0-9]+)*", text)]


def validate_resume_pdf(data: bytes, markdown: str) -> list[str]:
    """Raise PdfValidationError when the PDF does not preserve the resume."""
    pages = extract_pdf_pages(data)
    if any(not page.strip() for page in pages):
        raise PdfValidationError("The PDF contains a blank page.")
    extracted = "\n".join(pages)
    if not extracted.strip():
        raise PdfValidationError("The PDF text is empty.")
    source = [word.casefold() for word in _source_words(markdown)]
    found = _word_tokens(extracted)
    index = 0
    missing: list[str] = []
    for word in source:
        while index < len(found) and found[index] != word:
            index += 1
        if index >= len(found):
            missing.append(word)
        else:
            index += 1
    if missing:
        preview = ", ".join(missing[:8])
        raise PdfValidationError(f"PDF text is missing resume content: {preview}")
    return pages
