"""Turning an uploaded folder or archive into transcripts, without trusting any of it.

A transcription vendor's delivery is not clean: a zip with a nested folder, a stray
``.DS_Store``, a file in the wrong encoding, a PDF where text was expected, an empty file.
Every real file becomes exactly one item: a transcript, or a failure that says what was wrong
with it, so the person can see which file to fix. Operating-system clutter is left out
entirely; it was never a transcript.

An archive is read defensively: sizes in a zip's header are not believed (each entry is read
with a hard cap), the total is capped against zip bombs, and nothing is ever written to disk,
so a path like ``../../etc/passwd`` inside an archive is only ever a name.
"""

import io
import zipfile
import zlib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Final

from t2p.domain.extraction import MAX_TRANSCRIPT_CHARACTERS
from t2p.domain.imports.model import MAX_ITEMS

# A transcript is at most MAX_TRANSCRIPT_CHARACTERS characters; four bytes per character is the
# most UTF-8 can need, so a bigger file cannot be a usable transcript.
MAX_FILE_BYTES: Final = MAX_TRANSCRIPT_CHARACTERS * 4
MAX_UPLOAD_BYTES: Final = 50 * 1024 * 1024  # what one request may send
MAX_UNPACKED_BYTES: Final = 200 * 1024 * 1024  # what one archive may expand to
MAX_REFERENCE: Final = 200

_ZIP_MAGIC: Final = b"PK\x03\x04"
_EMPTY_ZIP_MAGIC: Final = b"PK\x05\x06"
_CLUTTER_NAMES: Final = frozenset({".ds_store", "thumbs.db", "desktop.ini"})


class InvalidUploadError(ValueError):
    """The upload as a whole cannot be used (not a single file in it can be read)."""


@dataclass(frozen=True)
class UploadedFile:
    name: str
    content: bytes


@dataclass(frozen=True)
class ReadFile:
    """One file of the upload: its text, or why it has none."""

    reference: str
    text: str | None
    problem: str | None

    def __post_init__(self) -> None:
        assert (self.text is None) != (self.problem is None)


def read_upload(files: Iterable[UploadedFile]) -> list[ReadFile]:
    """Every transcript in the upload, in a stable order. Zips are opened; anything else is
    one file. Raises ``InvalidUploadError`` when the upload itself is unusable."""
    read: list[ReadFile] = []
    total = 0
    for upload in files:
        total += len(upload.content)
        if total > MAX_UPLOAD_BYTES:
            raise InvalidUploadError(f"the upload is larger than {MAX_UPLOAD_BYTES // 2**20} MB")
        if _is_zip(upload):
            read.extend(_read_archive(upload))
        elif not _is_clutter(upload.name):
            read.append(decode(_reference(upload.name), upload.content))
        if len(read) > MAX_ITEMS:
            raise InvalidUploadError(f"at most {MAX_ITEMS} files in one import")

    if not read:
        raise InvalidUploadError("the upload contains no files")
    return read


def decode(reference: str, content: bytes) -> ReadFile:
    """A file's bytes as transcript text, or the reason they are not one."""
    if len(content) > MAX_FILE_BYTES:
        return ReadFile(reference, None, f"the file is larger than {MAX_FILE_BYTES:,} bytes")

    text: str | None = None
    for bom, encoding in (
        (b"\xef\xbb\xbf", "utf-8-sig"),
        (b"\xff\xfe", "utf-16"),
        (b"\xfe\xff", "utf-16"),
    ):
        if content.startswith(bom):
            try:
                text = content.decode(encoding)
            except UnicodeDecodeError:
                return ReadFile(reference, None, f"the file says it is {encoding} but is not")
            break
    else:
        if b"\x00" in content:
            return ReadFile(reference, None, "the file is binary, not text")
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as error:
            return ReadFile(
                reference,
                None,
                f"the file is not UTF-8 text (bad byte at position {error.start}); "
                "save it as UTF-8 and import it again",
            )

    if "\x00" in text:
        return ReadFile(reference, None, "the file is binary, not text")
    if not text.strip():
        return ReadFile(reference, None, "the file is empty")
    return ReadFile(reference, text, None)


def _read_archive(upload: UploadedFile) -> list[ReadFile]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(upload.content))
    except zipfile.BadZipFile as error:
        raise InvalidUploadError(f"{upload.name!r} is not a valid zip archive") from error

    read: list[ReadFile] = []
    unpacked = 0
    with archive:
        entries = sorted(
            (info for info in archive.infolist() if not info.is_dir()),
            key=lambda info: info.filename,
        )
        for info in entries:
            if _is_clutter(info.filename):
                continue
            reference = _reference(info.filename)
            if len(read) >= MAX_ITEMS:
                raise InvalidUploadError(f"at most {MAX_ITEMS} files in one import")
            if info.flag_bits & 0x1:
                read.append(ReadFile(reference, None, "the file is encrypted"))
                continue
            try:
                with archive.open(info) as entry:
                    # Never trust the header's size: read one byte past the limit to know.
                    content = entry.read(MAX_FILE_BYTES + 1)
            except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, OSError):
                # A damaged entry fails on its own; the rest of the archive is still read.
                read.append(ReadFile(reference, None, "the file is damaged and cannot be unpacked"))
                continue
            unpacked += len(content)
            if unpacked > MAX_UNPACKED_BYTES:
                raise InvalidUploadError(
                    f"the archive unpacks to more than {MAX_UNPACKED_BYTES // 2**20} MB"
                )
            read.append(decode(reference, content))
    return read


def _is_zip(upload: UploadedFile) -> bool:
    return upload.content.startswith((_ZIP_MAGIC, _EMPTY_ZIP_MAGIC))


def _is_clutter(name: str) -> bool:
    """Files an operating system leaves behind, never a transcript."""
    parts = PurePosixPath(name.replace("\\", "/")).parts
    return (
        not parts
        or "__MACOSX" in parts
        or parts[-1].casefold() in _CLUTTER_NAMES
        or parts[-1].startswith("._")
    )


def _reference(name: str) -> str:
    """The file's name as shown back to the person: its path, trimmed to fit."""
    cleaned = "/".join(
        part for part in PurePosixPath(name.replace("\\", "/")).parts if part not in ("/", "")
    )
    cleaned = "".join(ch for ch in cleaned if ch.isprintable()).strip() or "unnamed file"
    return cleaned if len(cleaned) <= MAX_REFERENCE else "…" + cleaned[-(MAX_REFERENCE - 1) :]
