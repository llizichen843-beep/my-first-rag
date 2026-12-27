"""Zero-dependency text extraction for text-based PDFs.

Only the standard library is used.  The parser understands indirect
objects (including object streams), FlateDecode content streams, the
page tree, simple and CID fonts, and ``ToUnicode`` CMaps -- which is
what carries Chinese text in most generated PDFs.

Honest boundaries, reported as errors instead of invented text:

* encrypted PDFs are not supported;
* scanned / image-only PDFs have no text layer, so extraction raises
  :class:`PdfNoTextError` rather than guessing (no OCR here);
* content streams with filters other than FlateDecode are rejected;
* layout is approximated from text-showing operators: line breaks come
  from ``Td``/``TD``/``T*``/``Tm`` moves and large ``TJ`` gaps become
  spaces.  Multi-column reading order follows the content stream.
"""

from __future__ import annotations

import base64
import binascii
import re
import zlib
from dataclasses import dataclass, field

MAX_PAGES = 2000
MAX_STREAM_BYTES = 64 * 1024 * 1024


class PdfError(Exception):
    """The file is not a readable (supported) PDF."""


class PdfNoTextError(PdfError):
    """The PDF has no extractable text layer (e.g. a scanned document)."""


@dataclass(frozen=True)
class PdfDocument:
    title: str
    pages: tuple[str, ...]  # page text, index 0 == page 1; may contain ""


# ---------------------------------------------------------------- objects

_OBJ_RE = re.compile(rb"(\d+)\s+(\d+)\s+obj\b(.*?)\bendobj", re.DOTALL)
_REF_RE = re.compile(rb"(\d+)\s+(\d+)\s+R\b")
_STREAM_RE = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.DOTALL)


@dataclass
class _Object:
    body: bytes  # dictionary / value part, stream removed
    stream: bytes | None = None


def _split_stream(body: bytes) -> _Object:
    match = _STREAM_RE.search(body)
    if not match:
        # A stream whose data itself contains "endstream" would need the
        # declared /Length; fall back to that when the simple scan fails.
        start = body.find(b"stream")
        if start >= 0:
            length = _dict_int(body, b"Length")
            data_start = start + len(b"stream")
            if body[data_start : data_start + 2] == b"\r\n":
                data_start += 2
            elif body[data_start : data_start + 1] in (b"\n", b"\r"):
                data_start += 1
            if length is not None and data_start + length <= len(body):
                return _Object(body[:start], body[data_start : data_start + length])
        return _Object(body, None)
    return _Object(body[: match.start()], match.group(1))


def _parse_objects(raw: bytes) -> dict[int, _Object]:
    objects: dict[int, _Object] = {}
    for match in _OBJ_RE.finditer(raw):
        objects[int(match.group(1))] = _split_stream(match.group(3))
    # Expand object streams (/ObjStm): compressed containers holding
    # further indirect objects, common in PDFs from modern generators.
    for obj in list(objects.values()):
        if b"/ObjStm" not in obj.body or obj.stream is None:
            continue
        count = _dict_int(obj.body, b"N")
        first = _dict_int(obj.body, b"First")
        if count is None or first is None:
            continue
        try:
            decoded = _decode_stream(obj)
        except PdfError:
            continue
        header = decoded[:first].split()
        pairs = list(zip(header[0::2], header[1::2]))
        for num_raw, offset_raw in pairs[:count]:
            try:
                num, offset = int(num_raw), int(offset_raw)
            except ValueError:
                continue
            end = first + len(decoded[first:])
            following = [int(o) for _, o in pairs if o.isdigit() and int(o) > offset]
            if following:
                end = first + min(following)
            if num not in objects:
                objects[num] = _Object(decoded[first + offset : end], None)
    return objects


def _decode_stream(obj: _Object) -> bytes:
    if obj.stream is None:
        raise PdfError("object has no stream")
    filters = _dict_names(obj.body, b"Filter")
    data = obj.stream
    for name in filters:
        if name in (b"FlateDecode", b"Fl"):
            try:
                data = zlib.decompress(data)
            except zlib.error:
                try:
                    data = zlib.decompressobj(-zlib.MAX_WBITS).decompress(data)
                except zlib.error as exc:
                    raise PdfError(f"corrupt FlateDecode stream: {exc}") from exc
        elif name in (b"ASCII85Decode", b"A85"):
            payload = data.strip()
            if not payload.startswith(b"<~"):
                payload = b"<~" + payload
            if not payload.endswith(b"~>"):
                payload = payload + b"~>"
            try:
                data = base64.a85decode(payload, adobe=True)
            except (ValueError, binascii.Error) as exc:
                raise PdfError(f"corrupt ASCII85Decode stream: {exc}") from exc
        elif name in (b"ASCIIHexDecode", b"AHx"):
            digits = re.sub(rb"\s+", b"", data.split(b">")[0])
            if len(digits) % 2:
                digits += b"0"
            try:
                data = bytes.fromhex(digits.decode("ascii"))
            except (ValueError, UnicodeDecodeError) as exc:
                raise PdfError(f"corrupt ASCIIHexDecode stream: {exc}") from exc
        elif name in (b"RunLengthDecode", b"RL"):
            out = bytearray()
            index = 0
            while index < len(data):
                length = data[index]
                index += 1
                if length == 128:
                    break
                if length < 128:
                    out.extend(data[index : index + length + 1])
                    index += length + 1
                else:
                    if index < len(data):
                        out.extend(data[index : index + 1] * (257 - length))
                    index += 1
            data = bytes(out)
        else:
            raise PdfError(f"unsupported stream filter: {name.decode('latin-1')}")
        if len(data) > MAX_STREAM_BYTES:
            raise PdfError("decoded stream exceeds size limit")
    return data


# ------------------------------------------------------------ dict helpers

def _dict_value(body: bytes, key: bytes) -> bytes | None:
    """Raw bytes following ``/key`` up to the next ``/key`` or ``>>``."""
    match = re.search(rb"/" + re.escape(key) + rb"(?![A-Za-z0-9])", body)
    if not match:
        return None
    rest = body[match.end() :]
    # Skip a nested dict/array value as one unit.
    stripped = rest.lstrip()
    if stripped.startswith(b"<<"):
        depth, index = 0, 0
        while index < len(stripped) - 1:
            pair = stripped[index : index + 2]
            if pair == b"<<":
                depth += 1
                index += 2
            elif pair == b">>":
                depth -= 1
                index += 2
                if depth == 0:
                    return stripped[:index]
            else:
                index += 1
        return stripped
    if stripped.startswith(b"["):
        depth, index = 0, 0
        while index < len(stripped):
            char = stripped[index : index + 1]
            if char == b"[":
                depth += 1
            elif char == b"]":
                depth -= 1
                if depth == 0:
                    return stripped[: index + 1]
            index += 1
        return stripped
    # Scalar value: it ends at the next /key or >>, but a leading /name
    # is the value itself, not the next key.
    offset = len(rest) - len(stripped)
    if stripped.startswith(b"/"):
        name = re.match(rb"/[^\s/<>\[\](){}%]+", stripped)
        offset += name.end() if name else 1
    end = re.search(rb"/[A-Za-z]|>>", rest[offset:])
    return (rest[: offset + end.start()] if end else rest).strip()


def _dict_ref(body: bytes, key: bytes) -> int | None:
    value = _dict_value(body, key)
    if value is None:
        return None
    match = _REF_RE.search(value)
    return int(match.group(1)) if match else None


def _dict_int(body: bytes, key: bytes) -> int | None:
    value = _dict_value(body, key)
    if value is None:
        return None
    match = re.search(rb"-?\d+", value)
    return int(match.group()) if match else None


def _dict_name(body: bytes, key: bytes) -> bytes | None:
    value = _dict_value(body, key)
    if value is None:
        return None
    match = re.search(rb"/([^\s/<>\[\](){}%]+)", value)
    return match.group(1) if match else None


def _dict_names(body: bytes, key: bytes) -> list[bytes]:
    value = _dict_value(body, key)
    if value is None:
        return []
    return re.findall(rb"/([^\s/<>\[\](){}%]+)", value)


def _dict_refs(body: bytes, key: bytes) -> list[int]:
    value = _dict_value(body, key)
    if value is None:
        return []
    return [int(m.group(1)) for m in _REF_RE.finditer(value)]


# ------------------------------------------------------------- text strings

_ESCAPES = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12,
            ord("("): 40, ord(")"): 41, ord("\\"): 92}


def _parse_literal(data: bytes, start: int) -> tuple[bytes, int]:
    """Parse a ``(...)`` literal string at ``start``; return bytes, next index."""
    out = bytearray()
    depth = 1
    index = start + 1
    while index < len(data) and depth:
        char = data[index]
        if char == 0x5C:  # backslash
            nxt = data[index + 1 : index + 2]
            if nxt and nxt[0] in _ESCAPES:
                out.append(_ESCAPES[nxt[0]])
                index += 2
            elif nxt.isdigit():
                octal = re.match(rb"[0-7]{1,3}", data[index + 1 :])
                out.append(int(octal.group(), 8) & 0xFF)
                index += 1 + len(octal.group())
            elif nxt in (b"\n", b"\r"):
                index += 2
                if nxt == b"\r" and data[index : index + 1] == b"\n":
                    index += 1
            else:
                out.extend(nxt)
                index += 2
        elif char == 0x28:
            depth += 1
            out.append(char)
            index += 1
        elif char == 0x29:
            depth -= 1
            if depth:
                out.append(char)
            index += 1
        else:
            out.append(char)
            index += 1
    return bytes(out), index


def _parse_hex(data: bytes, start: int) -> tuple[bytes, int]:
    end = data.find(b">", start)
    if end < 0:
        return b"", len(data)
    digits = re.sub(rb"\s+", b"", data[start + 1 : end])
    if len(digits) % 2:
        digits += b"0"
    try:
        return bytes.fromhex(digits.decode("ascii")), end + 1
    except (ValueError, UnicodeDecodeError):
        return b"", end + 1


def _decode_pdf_string(raw: bytes) -> str:
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace")
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le", errors="replace")
    return raw.decode("cp1252", errors="replace")


# ------------------------------------------------------------------- fonts

@dataclass
class _Font:
    to_unicode: dict[bytes, str] = field(default_factory=dict)
    code_lengths: tuple[int, ...] = (1,)
    cid: bool = False
    differences: dict[int, str] = field(default_factory=dict)

    def decode(self, raw: bytes) -> str:
        if raw.startswith(b"\xfe\xff"):
            return raw[2:].decode("utf-16-be", errors="replace")
        if self.to_unicode:
            out: list[str] = []
            index = 0
            while index < len(raw):
                for length in self.code_lengths:
                    piece = raw[index : index + length]
                    if len(piece) == length and piece in self.to_unicode:
                        out.append(self.to_unicode[piece])
                        index += length
                        break
                else:
                    index += self.code_lengths[-1]
            return "".join(out)
        if self.cid:
            if len(raw) % 2 == 0:
                return raw.decode("utf-16-be", errors="replace")
            return raw.decode("cp1252", errors="replace")
        return "".join(
            self.differences.get(byte) or bytes([byte]).decode("cp1252", errors="replace")
            for byte in raw
        )


# A bfrange wider than the whole two-byte CID codespace is malformed;
# expanding it entry by entry would let a tiny file exhaust memory/time.
_MAX_CMAP_RANGE = 0x10000


def _parse_tounicode(data: bytes) -> tuple[dict[bytes, str], tuple[int, ...]]:
    """Parse a ToUnicode CMap, skipping malformed entries.

    Odd-length hex, ranges whose end does not fit the code width,
    destinations that overflow their byte width, and absurdly wide
    ranges are skipped entry by entry instead of raising
    ``ValueError``/``OverflowError`` (or expanding billions of codes):
    one bad font table must not abort extraction of the whole file,
    let alone indexing of every other file in the directory.  Valid
    mappings in the same CMap still apply.
    """
    mapping: dict[bytes, str] = {}

    def cmap_bytes(hex_digits: bytes) -> bytes | None:
        if len(hex_digits) % 2:
            return None
        return bytes.fromhex(hex_digits.decode("ascii"))

    def dst_text(raw: bytes) -> str:
        if len(raw) % 2 == 0 and len(raw) >= 2:
            return raw.decode("utf-16-be", errors="replace")
        return raw.decode("cp1252", errors="replace")

    for block in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.DOTALL):
        for src, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            src_bytes, dst_bytes = cmap_bytes(src), cmap_bytes(dst)
            if src_bytes is not None and dst_bytes is not None:
                mapping[src_bytes] = dst_text(dst_bytes)
    for block in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.DOTALL):
        for lo, hi, dst in re.findall(
            rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block
        ):
            lo_bytes, hi_bytes, base = cmap_bytes(lo), cmap_bytes(hi), cmap_bytes(dst)
            if lo_bytes is None or hi_bytes is None or base is None:
                continue
            if len(hi_bytes) != len(lo_bytes):
                continue
            width = len(lo_bytes)
            start = int.from_bytes(lo_bytes, "big")
            stop = int.from_bytes(hi_bytes, "big")
            if stop < start or stop - start + 1 > _MAX_CMAP_RANGE:
                continue
            base_int = int.from_bytes(base, "big")
            value_width = max(len(base), 2)
            for offset, code in enumerate(range(start, stop + 1)):
                value = base_int + offset
                if value >= 1 << (8 * value_width):
                    break  # further offsets only overflow more
                mapping[code.to_bytes(width, "big")] = dst_text(
                    value.to_bytes(value_width, "big")
                )
        for lo, hi, array in re.findall(
            rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[(.*?)\]", block, re.DOTALL
        ):
            lo_bytes = cmap_bytes(lo)
            if lo_bytes is None or cmap_bytes(hi) is None:
                continue
            width = len(lo_bytes)
            start = int.from_bytes(lo_bytes, "big")
            destinations = re.findall(rb"<([0-9A-Fa-f]+)>", array)
            if len(destinations) > _MAX_CMAP_RANGE:
                continue
            for offset, dst in enumerate(destinations):
                code = start + offset
                if code >= 1 << (8 * width):
                    break
                dst_bytes = cmap_bytes(dst)
                if dst_bytes is not None:
                    mapping[code.to_bytes(width, "big")] = dst_text(dst_bytes)
    lengths = sorted({len(code) for code in mapping}, reverse=True)
    return mapping, tuple(lengths) or (1,)


def _load_font(objects: dict[int, _Object], ref: int) -> _Font:
    obj = objects.get(ref)
    if obj is None:
        return _Font()
    subtype = _dict_name(obj.body, b"Subtype") or b""
    font = _Font(cid=subtype in (b"Type0", b"CIDFontType0", b"CIDFontType2"))
    to_unicode_ref = _dict_ref(obj.body, b"ToUnicode")
    if to_unicode_ref is not None and to_unicode_ref in objects:
        try:
            font.to_unicode, font.code_lengths = _parse_tounicode(
                _decode_stream(objects[to_unicode_ref])
            )
        except (PdfError, ValueError, OverflowError):
            # A malformed CMap degrades to the fallback decoding; it
            # must never abort extraction/indexing of other files.
            pass
    encoding = _dict_value(obj.body, b"Encoding") or b""
    differences = _dict_value(encoding, b"Differences")
    if differences:
        code: int | None = None
        for token in re.findall(rb"\d+|/[^\s/<>\[\](){}%]+", differences):
            if token.isdigit():
                code = int(token)
            elif code is not None:
                name = token[1:].decode("latin-1")
                # /uniXXXX and /uXXXX glyph names carry the code point.
                match = re.fullmatch(r"uni([0-9A-Fa-f]{4})", name) or re.fullmatch(
                    r"u([0-9A-Fa-f]{4,6})", name
                )
                if match:
                    code_point = int(match.group(1), 16)
                    # Skip code points chr() rejects (> U+10FFFF) and
                    # lone surrogates, which would crash later when the
                    # extracted text is encoded as UTF-8 for chunking.
                    # The code still advances so later entries keep
                    # their numbering.
                    if code_point <= 0x10FFFF and not 0xD800 <= code_point <= 0xDFFF:
                        font.differences[code] = chr(code_point)
                code += 1
    return font


# ---------------------------------------------------------- content streams

_TOKEN_RE = re.compile(
    rb"""
    (?P<ws>\s+)
  | (?P<comment>%[^\r\n]*)
  | (?P<name>/[^\s/<>\[\](){}%]+)
  | (?P<number>-?\d+\.\d+|-?\d+)
  | (?P<op>[A-Za-z'\"*]+)
  | (?P<other>.)
    """,
    re.VERBOSE | re.DOTALL,
)


def _content_text(data: bytes, fonts: dict[bytes, _Font]) -> str:
    parts: list[str] = []
    stack: list = []
    font = _Font()
    index = 0

    def newline() -> None:
        if parts and not parts[-1].endswith("\n"):
            parts.append("\n")

    while index < len(data):
        char = data[index : index + 1]
        if char == b"(":
            value, index = _parse_literal(data, index)
            stack.append(("str", value))
            continue
        if char == b"<" and data[index + 1 : index + 2] != b"<":
            value, index = _parse_hex(data, index)
            stack.append(("str", value))
            continue
        if char == b"[":
            array, index = _parse_array(data, index)
            stack.append(("array", array))
            continue
        match = _TOKEN_RE.match(data, index)
        if not match:
            index += 1
            continue
        index = match.end()
        if match.lastgroup in ("ws", "comment", "other"):
            continue
        token = match.group()
        if match.lastgroup == "name":
            stack.append(("name", token[1:]))
        elif match.lastgroup == "number":
            stack.append(("num", float(token)))
        else:  # operator
            operands, stack = stack, []
            if token == b"Tf" and operands and operands[0][0] == "name":
                font = fonts.get(operands[0][1], _Font())
            elif token in (b"Tj", b"'", b'"'):
                if token != b"Tj":
                    newline()
                for kind, value in operands:
                    if kind == "str":
                        parts.append(font.decode(value))
            elif token == b"TJ":
                for kind, value in operands:
                    if kind != "array":
                        continue
                    for item_kind, item in value:
                        if item_kind == "str":
                            parts.append(font.decode(item))
                        elif item_kind == "num" and item < -200:
                            parts.append(" ")
            elif token in (b"Td", b"TD"):
                if len(operands) >= 2 and operands[1][0] == "num" and operands[1][1] != 0:
                    newline()
            elif token == b"T*":
                newline()
            elif token == b"Tm":
                newline()
            elif token == b"ET":
                newline()
    text = "".join(parts)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _parse_array(data: bytes, start: int) -> tuple[list, int]:
    items: list = []
    index = start + 1
    while index < len(data):
        char = data[index : index + 1]
        if char == b"]":
            return items, index + 1
        if char == b"(":
            value, index = _parse_literal(data, index)
            items.append(("str", value))
            continue
        if char == b"<" and data[index + 1 : index + 2] != b"<":
            value, index = _parse_hex(data, index)
            items.append(("str", value))
            continue
        match = _TOKEN_RE.match(data, index)
        if not match:
            index += 1
            continue
        index = match.end()
        if match.lastgroup == "number":
            items.append(("num", float(match.group())))
        elif match.lastgroup == "name":
            items.append(("name", match.group()[1:]))
    return items, index


# -------------------------------------------------------------------- pages

def _page_fonts(
    objects: dict[int, _Object], resources_body: bytes, cache: dict[int, _Font]
) -> dict[bytes, _Font]:
    font_dict = _dict_value(resources_body, b"Font")
    if font_dict is None:
        return {}
    ref = _REF_RE.search(font_dict)
    if ref and b"<<" not in font_dict:
        target = objects.get(int(ref.group(1)))
        font_dict = target.body if target else b""
    fonts: dict[bytes, _Font] = {}
    for name, num, _gen in re.findall(rb"/([^\s/<>\[\](){}%]+)\s+(\d+)\s+(\d+)\s+R", font_dict):
        ref_num = int(num)
        if ref_num not in cache:
            cache[ref_num] = _load_font(objects, ref_num)
        fonts[name] = cache[ref_num]
    return fonts


def _collect_pages(
    objects: dict[int, _Object], ref: int, inherited_resources: bytes, depth: int = 0
) -> list[tuple[int, bytes]]:
    """Return [(page object number, resources body)] in document order."""
    if depth > 20 or ref not in objects:
        return []
    obj = objects[ref]
    resources = inherited_resources
    own = _dict_value(obj.body, b"Resources")
    if own is not None:
        res_ref = _REF_RE.search(own)
        if res_ref and b"<<" not in own:
            target = objects.get(int(res_ref.group(1)))
            resources = target.body if target else resources
        else:
            resources = own
    if _dict_name(obj.body, b"Type") == b"Page":
        return [(ref, resources)]
    pages: list[tuple[int, bytes]] = []
    for kid in _dict_refs(obj.body, b"Kids"):
        pages.extend(_collect_pages(objects, kid, resources, depth + 1))
    return pages


def extract_pdf(raw: bytes) -> PdfDocument:
    """Extract per-page text from a text-based PDF.

    Raises :class:`PdfError` for non-PDF / encrypted / corrupt input and
    :class:`PdfNoTextError` when no page carries extractable text.
    """
    if not raw.lstrip().startswith(b"%PDF-"):
        raise PdfError("not a PDF file (missing %PDF- header)")
    if b"/Encrypt" in raw:
        raise PdfError("encrypted PDF is not supported")
    objects = _parse_objects(raw)
    if not objects:
        raise PdfError("corrupt PDF: no indirect objects found")

    catalog_ref = None
    for num, obj in objects.items():
        if _dict_name(obj.body, b"Type") == b"Catalog":
            catalog_ref = num
            break
    pages: list[tuple[int, bytes]] = []
    if catalog_ref is not None:
        pages_ref = _dict_ref(objects[catalog_ref].body, b"Pages")
        if pages_ref is not None:
            pages = _collect_pages(objects, pages_ref, b"")
    if not pages:
        pages = [
            (num, _dict_value(obj.body, b"Resources") or b"")
            for num, obj in sorted(objects.items())
            if _dict_name(obj.body, b"Type") == b"Page"
        ]
    if not pages:
        raise PdfError("corrupt PDF: no pages found")
    if len(pages) > MAX_PAGES:
        raise PdfError(f"PDF has more than {MAX_PAGES} pages")

    font_cache: dict[int, _Font] = {}
    page_texts: list[str] = []
    for page_ref, resources in pages:
        page = objects[page_ref]
        fonts = _page_fonts(objects, resources, font_cache)
        content_refs = _dict_refs(page.body, b"Contents")
        texts: list[str] = []
        for content_ref in content_refs:
            content = objects.get(content_ref)
            if content is None or content.stream is None:
                continue
            texts.append(_content_text(_decode_stream(content), fonts))
        if not content_refs and page.stream is not None:
            texts.append(_content_text(_decode_stream(page), fonts))
        page_texts.append("\n".join(t for t in texts if t).strip())

    if not any(text.strip() for text in page_texts):
        raise PdfNoTextError(
            "no extractable text layer (scanned/image-only PDF is not supported; OCR required)"
        )

    title = ""
    info_match = re.search(rb"/Info\s+(\d+)\s+\d+\s+R", raw)
    if info_match:
        info = objects.get(int(info_match.group(1)))
        if info is not None:
            value = _dict_value(info.body, b"Title") or b""
            value = value.strip()
            if value.startswith(b"("):
                title = _decode_pdf_string(_parse_literal(value, 0)[0]).strip()
            elif value.startswith(b"<"):
                title = _decode_pdf_string(_parse_hex(value, 0)[0]).strip()
    return PdfDocument(title=title, pages=tuple(page_texts))
