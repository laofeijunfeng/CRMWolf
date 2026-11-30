"""Retention purge for assistant image attachments: scope, boundary, idempotency, and per-file fault isolation."""

import logging
import os
from pathlib import Path

import pytest

from app.services.file_storage import AssistantAttachmentPurgeStats, FileStorageService

NOW = 1_800_000_000.0
DAY = 86_400


def _file(path: Path, age_days: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    mtime = NOW - age_days * DAY
    os.utime(path, (mtime, mtime))
    return path


@pytest.fixture
def storage(tmp_path) -> FileStorageService:
    return FileStorageService(base_dir=str(tmp_path))


def test_purge_deletes_only_attachments_at_or_past_90_days(storage, tmp_path):
    boundary = _file(tmp_path / "assistant_attachments/1/2/boundary.png", 90)
    ancient = _file(tmp_path / "assistant_attachments/9/8/ancient.jpg", 400)
    young = _file(tmp_path / "assistant_attachments/1/2/young.png", 89.99)
    contract = _file(tmp_path / "contracts/1/2/old.pdf", 400)
    loose = _file(tmp_path / "old.png", 400)

    stats = storage.purge_expired_assistant_attachments(now=NOW)

    assert stats == AssistantAttachmentPurgeStats(scanned=3, deleted=2, failed=0)
    assert not boundary.exists()
    assert not ancient.exists()
    assert young.exists() and contract.exists() and loose.exists()
    assert (tmp_path / "assistant_attachments/1/2").is_dir()


def test_purge_is_idempotent(storage, tmp_path):
    _file(tmp_path / "assistant_attachments/1/2/old.png", 100)

    storage.purge_expired_assistant_attachments(now=NOW)

    assert storage.purge_expired_assistant_attachments(now=NOW) == AssistantAttachmentPurgeStats(0, 0, 0)


def test_purge_without_attachment_root_is_a_noop(storage, tmp_path):
    contract = _file(tmp_path / "contracts/old.pdf", 400)

    assert storage.purge_expired_assistant_attachments(now=NOW) == AssistantAttachmentPurgeStats(0, 0, 0)
    assert contract.exists()


def test_purge_logs_failed_file_and_continues(storage, tmp_path, monkeypatch, caplog):
    stuck = _file(tmp_path / "assistant_attachments/1/2/stuck.png", 100)
    other = _file(tmp_path / "assistant_attachments/1/3/other.png", 100)
    real_remove = os.remove

    def remove(path):
        if Path(path) == stuck:
            raise PermissionError(13, "Permission denied")
        real_remove(path)

    monkeypatch.setattr(os, "remove", remove)

    with caplog.at_level(logging.WARNING):
        stats = storage.purge_expired_assistant_attachments(now=NOW)

    assert stats == AssistantAttachmentPurgeStats(scanned=2, deleted=1, failed=1)
    assert stuck.exists() and not other.exists()
    assert str(stuck) in caplog.text


def test_purge_counts_concurrently_removed_file_as_deleted(storage, tmp_path, monkeypatch):
    gone = _file(tmp_path / "assistant_attachments/1/2/gone.png", 100)
    real_remove = os.remove

    def remove(path):
        real_remove(path)
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(os, "remove", remove)

    assert storage.purge_expired_assistant_attachments(now=NOW) == AssistantAttachmentPurgeStats(1, 1, 0)
    assert not gone.exists()


def test_purge_never_follows_or_removes_symlinks(storage, tmp_path):
    outside_file = _file(tmp_path / "contracts/secret.pdf", 400)
    outside_dir_file = _file(tmp_path / "invoices/1/old.pdf", 400)
    links = tmp_path / "assistant_attachments/1/2"
    links.mkdir(parents=True)
    (links / "file-link.png").symlink_to(outside_file)
    (links / "dir-link").symlink_to(outside_dir_file.parent, target_is_directory=True)

    assert storage.purge_expired_assistant_attachments(now=NOW) == AssistantAttachmentPurgeStats(0, 0, 0)
    assert outside_file.exists() and outside_dir_file.exists()
    assert (links / "file-link.png").is_symlink()
