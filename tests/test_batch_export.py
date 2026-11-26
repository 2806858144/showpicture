import pytest
from PySide6.QtCore import QByteArray

from editor.batch_export import BatchOptions, reserve_destination
from editor.export_workflow import ExportQueue
from editor.pipeline import EditSettings
from fileio.images import save_new_encoded


def options(directory):
    return BatchOptions(directory, 0, b"png", 95, "suffix", "")


def test_case_insensitive_collision_and_numbering(tmp_path):
    used = {"photo.png", "photo-2.png"}
    assert reserve_destination(options(tmp_path), "PHOTO", used).name == "PHOTO-3.png"
    assert reserve_destination(options(tmp_path), "photo", used).name == "photo-4.png"


@pytest.mark.parametrize("stem", ["CON", "NuL", "AUX", "PRN", "COM1", "lpt9", "con.backup"])
def test_reject_windows_reserved_name(tmp_path, stem):
    with pytest.raises(ValueError):
        reserve_destination(options(tmp_path), stem, set())


def test_allow_prefix_shared_with_reserved_name(tmp_path):
    assert reserve_destination(options(tmp_path), "CON-photo", set()).name == "CON-photo.png"


@pytest.mark.parametrize("affix", ["sub/file", "sub\\file", "colon:", "nul\0"])
def test_reject_windows_filename_characters(tmp_path, affix):
    with pytest.raises(ValueError):
        BatchOptions(tmp_path, 0, b"png", 95, "suffix", affix).validate()


def test_late_collision_does_not_overwrite_a_file(tmp_path):
    used = set()
    original = reserve_destination(options(tmp_path), "photo", used)
    original.write_bytes(b"existing file")
    with pytest.raises(FileExistsError):
        save_new_encoded(QByteArray(b"new file"), original)
    fallback = reserve_destination(options(tmp_path), "photo", used)
    save_new_encoded(QByteArray(b"new file"), fallback)
    assert original.read_bytes() == b"existing file"
    assert fallback.name == "photo-2.png" and fallback.read_bytes() == b"new file"


def test_replacing_queue_entry_preserves_position(tmp_path):
    queue = ExportQueue()
    first, other = tmp_path / "a.png", tmp_path / "b.png"
    edits, revised = EditSettings(), EditSettings(rotation=1)
    assert not queue.enqueue(first, edits)
    assert not queue.enqueue(other, edits)
    assert queue.enqueue(first, revised)
    assert tuple(queue.entries) == (first, other)
    assert queue.contains(first, revised) and not queue.contains(first, edits)
