"""Tests for annotation sidecar storage."""
import json
from pathlib import Path

import pytest

from html_drop_server.storage.annotations import (
    ANNO_AUTHOR,
    AnnotationStorageError,
    add,
    count,
    delete,
    delete_all_for,
    list_for,
    load,
    normalize_quote,
    ulid_new,
)


@pytest.fixture
def docroot(tmp_path):
    p = tmp_path / "docroot"
    p.mkdir()
    return p


def test_add_appends_with_stable_metadata(docroot):
    # goal: annotations append atomically with one stable owner identity
    # case: two adds to the same document
    # checks: file mode, ids, quote/comment, author and ordering
    first = add(docroot, "design.html", "first", "c1")
    second = add(docroot, "design.html", "second", "c2")
    meta = docroot / "design.html.meta"
    assert meta.stat().st_mode & 0o777 == 0o644
    assert len(first["id"]) == len(second["id"]) == 26
    assert first["author"] == second["author"] == ANNO_AUTHOR
    assert [e["quote"] for e in list_for(docroot, "design.html")] == [
        "first",
        "second",
    ]
    assert not (docroot / "design.html.meta.tmp").exists()


def test_add_validates_limits_and_preserves_corrupt_sidecars(docroot):
    # goal: invalid input fails before replacing existing data
    # case: long quote/comment and a malformed sidecar
    # checks: quote truncation, comment rejection and unchanged corruption
    entry = add(docroot, "design.html", "x" * 500, "c")
    assert len(entry["quote"]) == 200
    with pytest.raises(ValueError):
        add(docroot, "design.html", "q", "x" * 2001)

    meta = docroot / "broken.html.meta"
    meta.write_text("{broken", encoding="utf-8")
    with pytest.raises(AnnotationStorageError):
        add(docroot, "broken.html", "q", "c")
    assert meta.read_text(encoding="utf-8") == "{broken"


def test_list_and_count_empty_and_nonzero(docroot):
    # goal: absent sidecars look empty without creating files
    # case: missing then populated document
    # checks: zero/empty, then count matches list
    assert list_for(docroot, "missing.html") == []
    assert count(docroot, "missing.html") == 0
    add(docroot, "design.html", "a", "x")
    add(docroot, "design.html", "b", "y")
    assert count(docroot, "design.html") == 2
    assert len(list_for(docroot, "design.html")) == 2


def test_delete_handles_existing_and_missing_ids(docroot):
    # goal: delete distinguishes a removed entry from missing state
    # case: existing id, unknown id, then a missing sidecar
    # checks: True/False and entry removal
    entry = add(docroot, "design.html", "q", "c")
    assert delete(docroot, "design.html", entry["id"]) is True
    assert count(docroot, "design.html") == 0
    assert delete(docroot, "design.html", "NONEXISTENT") is False
    assert delete(docroot, "missing.html", "any") is False


def test_delete_all_removes_only_the_sidecar(docroot):
    # goal: document deletion cascades annotations without touching HTML
    # case: populated sidecar then absent target
    # checks: sidecar gone, HTML intact, repeated delete False
    (docroot / "design.html").write_text("<h1>x</h1>")
    add(docroot, "design.html", "q", "c")
    assert delete_all_for(docroot, "design.html") is True
    assert (docroot / "design.html").exists()
    assert not (docroot / "design.html.meta").exists()
    assert delete_all_for(docroot, "design.html") is False


def test_delete_all_surfaces_unlink_failure(docroot, monkeypatch):
    # goal: a failed cleanup is reported, not treated as success
    # case: unlink raises after a sidecar exists
    # checks: AnnotationStorageError with the OS reason
    add(docroot, "design.html", "q", "c")

    def boom(self):
        raise OSError("simulated unlink failure")

    monkeypatch.setattr(Path, "unlink", boom)
    with pytest.raises(AnnotationStorageError, match="simulated unlink failure"):
        delete_all_for(docroot, "design.html")


def test_save_failure_keeps_previous_sidecar_and_cleans_tmp(docroot, monkeypatch):
    # goal: failed writes never lose the last readable sidecar
    # case: os.replace fails during an add
    # checks: previous bytes survive and tmp is removed
    add(docroot, "design.html", "q", "first")
    before = (docroot / "design.html.meta").read_bytes()

    def fail_replace(src, dst):
        raise OSError("simulated disk full")

    monkeypatch.setattr("os.replace", fail_replace)
    with pytest.raises(AnnotationStorageError, match="simulated disk full"):
        add(docroot, "design.html", "q", "second")
    assert (docroot / "design.html.meta").read_bytes() == before
    assert not (docroot / "design.html.meta.tmp").exists()


def test_load_rejects_corrupt_sidecars(docroot):
    # goal: corruption is visible instead of masquerading as no annotations
    # case: invalid UTF-8, malformed JSON, wrong root and wrong list type
    # checks: every malformed payload raises AnnotationStorageError
    for payload in (
        b"\xff\xfe\x80",
        b"{broken",
        b"[]",
        b'{"version":1,"annotations":"not-a-list"}',
    ):
        (docroot / "example.meta").write_bytes(payload)
        with pytest.raises(AnnotationStorageError):
            load(docroot, "example")


def test_load_normalizes_legacy_password_derived_author(docroot):
    # goal: old annotations remain manageable after the identity migration
    # case: sidecar contains tk_<hash> author
    # checks: read path exposes the stable owner
    sidecar = {
        "version": 1,
        "annotations": [
            {
                "id": "A" * 26,
                "quote": "q",
                "comment": "c",
                "author": "tk_1234abcd",
                "ts": 1,
            }
        ],
    }
    (docroot / "design.html.meta").write_text(json.dumps(sidecar), encoding="utf-8")
    assert list_for(docroot, "design.html")[0]["author"] == ANNO_AUTHOR


def test_ulid_and_quote_normalization_contract():
    # goal: ids are URL-safe while quote matching tolerates whitespace
    # case: generated ids and normalized text
    # checks: 26 uppercase chars, uniqueness and CJK preservation
    ids = {ulid_new() for _ in range(1000)}
    assert len(ids) == 1000
    assert all(len(value) == 26 and value.isalnum() and value.isupper() for value in ids)
    assert normalize_quote("  hello\n\n world  ") == "hello world"
    assert normalize_quote("你好，世界") == "你好，世界"