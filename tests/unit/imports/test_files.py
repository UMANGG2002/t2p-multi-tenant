"""Reading an upload: every file becomes one transcript or one reason, and nothing is trusted."""

import io
import zipfile

import pytest

from t2p.domain.imports import files as module
from t2p.domain.imports.files import (
    MAX_FILE_BYTES,
    InvalidUploadError,
    ReadFile,
    UploadedFile,
    decode,
    read_upload,
)


def zipped(entries: dict[str, bytes], *, method: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", method) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


# ---------------------------------------------------------------------------------- decoding


@pytest.mark.parametrize(
    ("content", "text"),
    [
        (b"Advisor: hi", "Advisor: hi"),
        (b"\xef\xbb\xbfAdvisor: hi", "Advisor: hi"),  # UTF-8 with a byte order mark
        ("Advisor: hi".encode("utf-16"), "Advisor: hi"),  # UTF-16 with its BOM
        ("Se\u00f1or Pe\u00f1a: hola".encode(), "Se\u00f1or Pe\u00f1a: hola"),
    ],
    ids=["utf8", "utf8-bom", "utf16", "accents"],
)
def test_text_in_a_known_encoding_is_read(content: bytes, text: str) -> None:
    assert decode("a.txt", content) == ReadFile("a.txt", text, None)


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        (b"%PDF-1.7\x00\x01", "binary"),
        ("Se\u00f1or".encode("latin-1"), "not UTF-8"),
        (b"", "empty"),
        (b"  \n\t ", "empty"),
        (b"\xff\xfe\x00\xd8", "says it is utf-16"),  # a BOM, then a broken surrogate
        (b"x" * (MAX_FILE_BYTES + 1), "larger than"),
    ],
    ids=["binary", "latin1", "empty", "whitespace", "broken-utf16", "too-big"],
)
def test_a_file_without_usable_text_says_why(content: bytes, problem: str) -> None:
    read = decode("a.txt", content)

    assert read.text is None
    assert read.problem is not None and problem in read.problem


def test_a_decoded_nul_is_still_binary() -> None:
    read = decode("a.txt", "hello\x00world".encode("utf-16"))

    assert read.problem == "the file is binary, not text"


# ---------------------------------------------------------------------------------- archives


def test_an_archive_is_opened_in_a_stable_order_with_folders_kept_in_the_name() -> None:
    archive = zipped({"b/two.txt": b"two", "a/one.txt": b"one", "three.txt": b"three"})

    read = read_upload([UploadedFile("delivery.zip", archive)])

    assert [(entry.reference, entry.text) for entry in read] == [
        ("a/one.txt", "one"),
        ("b/two.txt", "two"),
        ("three.txt", "three"),
    ]


def test_operating_system_clutter_is_left_out() -> None:
    archive = zipped(
        {
            "call.txt": b"a call",
            ".DS_Store": b"\x00",
            "folder/Thumbs.db": b"\x00",
            "__MACOSX/folder/._call.txt": b"\x00",
            "folder/._call.txt": b"\x00",
            "folder/desktop.ini": b"x",
        }
    )

    read = read_upload([UploadedFile("d.zip", archive)])

    assert [entry.reference for entry in read] == ["call.txt"]


def test_a_path_inside_an_archive_is_only_ever_a_name() -> None:
    archive = zipped({"../../etc/passwd": b"root:x:0:0", "/abs/path.txt": b"abs"})

    read = read_upload([UploadedFile("d.zip", archive)])

    assert sorted(entry.reference for entry in read) == ["../../etc/passwd", "abs/path.txt"]


def test_a_header_that_understates_a_files_size_is_not_believed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(module, "MAX_FILE_BYTES", 10)
    archive = zipped({"big.txt": b"x" * 100})

    read = read_upload([UploadedFile("d.zip", archive)])

    assert read[0].problem is not None and "larger than" in read[0].problem


def test_an_archive_that_expands_too_far_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "MAX_UNPACKED_BYTES", 1_000)
    archive = zipped({f"call-{n}.txt": b"x" * 400 for n in range(5)})

    with pytest.raises(InvalidUploadError, match="unpacks to more than"):
        read_upload([UploadedFile("bomb.zip", archive)])


def test_too_many_files_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "MAX_ITEMS", 2)
    archive = zipped({f"call-{n}.txt": b"x" for n in range(3)})

    with pytest.raises(InvalidUploadError, match="at most 2 files"):
        read_upload([UploadedFile("d.zip", archive)])


def test_too_many_loose_files_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "MAX_ITEMS", 2)

    with pytest.raises(InvalidUploadError, match="at most 2 files"):
        read_upload([UploadedFile(f"{n}.txt", b"x") for n in range(3)])


def test_too_large_an_upload_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "MAX_UPLOAD_BYTES", 10)

    with pytest.raises(InvalidUploadError, match="larger than"):
        read_upload([UploadedFile("a.txt", b"x" * 11)])


def test_an_encrypted_entry_is_recorded_not_opened() -> None:
    archive = bytearray(zipped({"secret.txt": b"hidden"}, method=zipfile.ZIP_STORED))
    # Set the "encrypted" flag in both the local header and the central directory.
    for header in (b"PK\x03\x04", b"PK\x01\x02"):
        at = archive.find(header)
        flag = at + (6 if header == b"PK\x03\x04" else 8)
        archive[flag] |= 0x1

    read = read_upload([UploadedFile("d.zip", bytes(archive))])

    assert read == [ReadFile("secret.txt", None, "the file is encrypted")]


def test_a_corrupt_entry_is_recorded_and_the_rest_still_read() -> None:
    archive = bytearray(zipped({"a.txt": b"first call", "b.txt": b"second call"}))
    start = archive.find(b"PK\x03\x04") + 30 + len("a.txt")
    archive[start : start + 4] = b"\xff\xff\xff\xff"  # damage a's compressed data

    read = read_upload([UploadedFile("d.zip", bytes(archive))])

    assert read[0] == ReadFile("a.txt", None, "the file is damaged and cannot be unpacked")
    assert read[1] == ReadFile("b.txt", "second call", None)


def test_a_file_that_only_looks_like_a_zip_is_refused() -> None:
    with pytest.raises(InvalidUploadError, match="not a valid zip"):
        read_upload([UploadedFile("d.zip", b"PK\x03\x04 nope")])


def test_an_upload_with_nothing_in_it_is_refused() -> None:
    with pytest.raises(InvalidUploadError, match="no files"):
        read_upload([UploadedFile(".DS_Store", b"x")])


@pytest.mark.parametrize(
    ("name", "reference"),
    [
        ("folder\\windows\\call.txt", "folder/windows/call.txt"),
        ("bad\x07name.txt", "badname.txt"),
        ("", "unnamed file"),
        ("a" * 300 + ".txt", "…" + ("a" * 300 + ".txt")[-199:]),
    ],
    ids=["backslashes", "control-char", "empty", "too-long"],
)
def test_names_are_cleaned_for_display(name: str, reference: str) -> None:
    assert module._reference(name) == reference  # pyright: ignore[reportPrivateUsage]
