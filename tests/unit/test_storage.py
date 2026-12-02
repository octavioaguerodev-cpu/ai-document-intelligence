from __future__ import annotations

import pytest

from app.services.storage import LocalStorage, StorageError


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path / "storage")


def test_save_is_content_addressed_and_idempotent(storage):
    digest_one, key_one = storage.save(b"%PDF-1.7 first")
    digest_two, key_two = storage.save(b"%PDF-1.7 first")

    assert digest_one == digest_two
    assert key_one == key_two
    assert storage.exists(key_one)
    assert storage.read(key_one) == b"%PDF-1.7 first"
    assert key_one.startswith(digest_one[:2] + "/")
    assert key_one.endswith(digest_one + ".pdf")


def test_delete_is_idempotent(storage):
    _, key = storage.save(b"%PDF-1.7 second")
    storage.delete(key)
    assert not storage.exists(key)
    storage.delete(key)


@pytest.mark.parametrize(
    "key",
    [
        "",
        "../escape.pdf",
        "aa/../../escape.pdf",
        "aa/short.pdf",
        "aa/" + "z" * 64 + ".pdf",
    ],
)
def test_invalid_storage_keys_are_rejected(storage, key):
    with pytest.raises(StorageError):
        storage.path_for(key)
