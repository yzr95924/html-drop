"""Tests for file-name validation, atomic storage and file listing."""
import pytest

from html_drop_server import _legacy_storage as storage
from html_drop_server._legacy_storage import (
    Conflict,
    DocrootUnwritable,
    InvalidName,
    TooLarge,
    delete,
    list_files,
    upload,
    validate_name,
)


def test_validate_name_accepts_supported_forms():
    # goal: normal document names remain valid
    # case: punctuation, uppercase suffix and the maximum length
    # checks: none of the supported forms raise
    for name in (
        "design.html",
        "meeting-2026-08-01.html",
        "draft.v2.html",
        "draft_v2.html",
        "DESIGN.HTML",
        "a" * 195 + ".html",
    ):
        validate_name(name)


def test_validate_name_rejects_bad_structure():
    # goal: names cannot escape the flat docroot or carry unsafe characters
    # case: traversal, slash, wrong suffix, whitespace and non-ASCII
    # checks: all are rejected as InvalidName
    for name in (
        "../etc/passwd.html",
        "sub/dir.html",
        "notes.md",
        "design",
        "design page.html",
        "中文.html",
        "design\npage.html",
    ):
        with pytest.raises(InvalidName):
            validate_name(name)


def test_validate_name_rejects_length_empty_and_non_string():
    # goal: invalid input types and lengths fail at the boundary
    # case: oversized, empty and non-string values
    # checks: each raises with the expected reason
    with pytest.raises(InvalidName, match="exceeds max"):
        validate_name("a" * 196 + ".html")
    with pytest.raises(InvalidName, match="non-empty"):
        validate_name("")
    with pytest.raises(InvalidName, match="must be a string"):
        validate_name(123)


def test_upload_writes_metadata_and_optional_title(tmp_path):
    # goal: uploads are atomic and report the stored file correctly
    # case: titled HTML, untitled HTML and empty content
    # checks: bytes, mode, size, title and tmp cleanup
    docroot = tmp_path / "notes"
    docroot.mkdir()

    info = upload(
        docroot,
        "design.html",
        "<html><head><title>My Doc</title></head></html>",
        max_size=10_000,
    )
    assert info.name == "design.html"
    assert info.title == "My Doc"
    assert info.size == len("<html><head><title>My Doc</title></head></html>")
    assert (docroot / "design.html").stat().st_mode & 0o777 == 0o644
    assert not (docroot / "design.html.tmp").exists()

    untitled = upload(
        docroot, "plain.html", "<html><body>x</body></html>", max_size=10_000
    )
    assert untitled.title is None

    empty = upload(docroot, "empty.html", "", max_size=10_000)
    assert empty.size == 0
    assert (docroot / "empty.html").exists()


def test_title_is_html_unescaped(tmp_path):
    # goal: `<title>` entities show as text in the file list
    # case: upload an HTML whose title contains "&amp;"
    # checks: the listed title is unescaped
    docroot = tmp_path / "notes"
    docroot.mkdir()

    upload(
        docroot,
        "q-and-a.html",
        "<html><head><title>Q&amp;A 汇总</title></head></html>",
        max_size=10_000,
    )

    info = list_files(docroot)[0]
    assert info.title == "Q&A 汇总"


def test_upload_rejects_invalid_inputs(tmp_path):
    # goal: invalid destinations and oversized content never reach disk
    # case: bad name, missing/non-directory docroot and too-large content
    # checks: each maps to its domain error
    docroot = tmp_path / "notes"
    docroot.mkdir()
    with pytest.raises(InvalidName):
        upload(docroot, "../escape.html", "x", max_size=10_000)
    with pytest.raises(DocrootUnwritable):
        upload(tmp_path / "missing", "design.html", "x", max_size=10_000)

    file_path = tmp_path / "not-a-dir"
    file_path.write_text("x")
    with pytest.raises(DocrootUnwritable):
        upload(file_path, "design.html", "x", max_size=10_000)

    with pytest.raises(TooLarge, match="exceeds max_file_size"):
        upload(docroot, "design.html", "x" * 11, max_size=10)


def test_upload_conflict_and_force_preserve_case(tmp_path):
    # goal: case variants are one logical file and force replaces atomically
    # case: same-name and case-variant conflicts with/without force
    # checks: conflicts raise; force preserves the original on-disk casing
    docroot = tmp_path / "notes"
    docroot.mkdir()
    upload(docroot, "same.html", "first", max_size=10_000)
    with pytest.raises(Conflict):
        upload(docroot, "same.html", "second", max_size=10_000)
    info = upload(docroot, "same.html", "second", max_size=10_000, force=True)
    assert info.size == len("second")
    assert (docroot / "same.html").read_text() == "second"

    upload(docroot, "DESIGN.HTML", "third", max_size=10_000)
    with pytest.raises(Conflict):
        upload(docroot, "design.html", "fourth", max_size=10_000)
    upload(docroot, "design.html", "fifth", max_size=10_000, force=True)
    assert (docroot / "DESIGN.HTML").read_text() == "fifth"
    assert sorted(p.name for p in docroot.iterdir()) == ["DESIGN.HTML", "same.html"]


def test_upload_cleans_tmp_on_replace_failure(tmp_path, monkeypatch):
    # goal: a failed atomic replace leaves neither a partial file nor tmp
    # case: os.replace raises
    # checks: the original error propagates and tmp is removed
    docroot = tmp_path / "notes"
    docroot.mkdir()

    def boom(*args, **kwargs):
        raise OSError("simulated disk full")

    monkeypatch.setattr("os.replace", boom)
    with pytest.raises(OSError):
        upload(docroot, "design.html", "x", max_size=10_000)
    assert not (docroot / "design.html.tmp").exists()


def test_upload_rejects_symlink_escape(tmp_path):
    # goal: a valid filename cannot follow a symlink outside docroot
    # case: docroot contains an outward-pointing symlink
    # checks: upload rejects it
    docroot = tmp_path / "notes"
    docroot.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.html").write_text("secret")
    (docroot / "escape.html").symlink_to(outside / "secret.html")
    with pytest.raises(InvalidName, match="outside docroot"):
        upload(docroot, "escape.html", "x", max_size=10_000)


def test_list_files_filters_and_reports_metadata(tmp_path):
    # goal: the public list contains only readable top-level HTML
    # case: valid, binary, non-HTML, subdirectory and missing docroot
    # checks: metadata is reported and everything else is skipped
    docroot = tmp_path / "notes"
    docroot.mkdir()
    (docroot / "a.html").write_text("<title>A</title>hello")
    (docroot / "binary.html").write_bytes(b"\xff\xfe\x00bad")
    (docroot / "readme.txt").write_text("hi")
    sub = docroot / "sub"
    sub.mkdir()
    (sub / "deep.html").write_text("x")

    files = list_files(docroot)
    by_name = {f.name: f for f in files}
    assert set(by_name) == {"a.html", "binary.html"}
    assert by_name["a.html"].size == len("<title>A</title>hello")
    assert by_name["a.html"].title == "A"
    assert by_name["a.html"].mtime > 0
    assert by_name["binary.html"].title is None
    assert list_files(tmp_path / "missing") == []


def test_list_files_reads_only_prefix_for_early_title(tmp_path, monkeypatch):
    # goal: an early title avoids scanning the rest of a large document
    # case: a 128 KiB document whose title is at the beginning
    # checks: the parser receives one bounded block
    docroot = tmp_path / "notes"
    docroot.mkdir()
    content = "<title>Early</title>" + "x" * (128 * 1024)
    (docroot / "early.html").write_text(content)

    parsed = []
    original = storage._parse_title

    def record(text):
        parsed.append(text)
        return original(text)

    monkeypatch.setattr(storage, "_parse_title", record)
    info = list_files(docroot)[0]
    assert info.title == "Early"
    assert len(parsed) == 1
    assert len(parsed[0]) < len(content)


def test_list_files_falls_back_for_late_title(tmp_path):
    # goal: a title beyond the bounded prefix is still discovered
    # case: the title starts after 128 KiB of leading content
    # checks: fallback reports the title
    docroot = tmp_path / "notes"
    docroot.mkdir()
    content = "x" * (128 * 1024) + "<title>Late</title>"
    (docroot / "late.html").write_text(content)

    info = list_files(docroot)[0]
    assert info.title == "Late"


def test_delete_success_and_missing(tmp_path):
    # goal: deleting is explicit while a missing target is idempotent
    # case: existing then repeated delete
    # checks: True then False, file gone
    docroot = tmp_path / "notes"
    docroot.mkdir()
    (docroot / "design.html").write_text("x")
    assert delete(docroot, "design.html") is True
    assert not (docroot / "design.html").exists()
    assert delete(docroot, "design.html") is False


def test_delete_rejects_bad_name_and_missing_docroot(tmp_path):
    # goal: delete shares the upload path validation
    # case: traversal and absent docroot
    # checks: InvalidName and DocrootUnwritable respectively
    docroot = tmp_path / "notes"
    docroot.mkdir()
    with pytest.raises(InvalidName):
        delete(docroot, "../escape.html")
    with pytest.raises(DocrootUnwritable):
        delete(tmp_path / "missing", "design.html")