import pytest

from breakmcp.sandbox import SandboxError, describe_files, fresh_copy


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "files"
    (folder / "notes").mkdir(parents=True)
    (folder / "notes" / "draft.txt").write_text("buy milk", encoding="utf-8")
    return folder


def test_changing_a_copy_leaves_the_original_and_the_next_copy_alone(folder):
    with fresh_copy(folder) as first:
        (first / "notes" / "draft.txt").rename(first / "final.txt")

    with fresh_copy(folder) as second:
        assert (second / "notes" / "draft.txt").read_text("utf-8") == "buy milk"
        assert not (second / "final.txt").exists()
    assert (folder / "notes" / "draft.txt").exists()


def test_the_copy_is_deleted_even_after_a_crash(folder):
    with pytest.raises(RuntimeError), fresh_copy(folder) as copy:
        assert copy.exists()
        raise RuntimeError("the case crashed")

    assert not copy.exists()


def test_a_missing_folder_is_reported(tmp_path):
    with (
        pytest.raises(SandboxError, match="could not copy"),
        fresh_copy(tmp_path / "nope"),
    ):
        pass
    with pytest.raises(SandboxError, match="is not a folder"):
        describe_files(tmp_path / "nope")


def test_describe_files_shows_text_but_not_images(folder):
    (folder / "photo.png").write_bytes(b"\x89PNG")

    assert describe_files(folder) == (
        "File notes/draft.txt:\nbuy milk\n\nFile photo.png (4 bytes, not text)"
    )


def _link(link, target, **kwargs):
    try:
        link.symlink_to(target, **kwargs)
    except OSError:
        pytest.skip("this system does not allow making links")


def test_a_link_out_of_the_folder_is_refused(folder, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("not practice data", encoding="utf-8")
    _link(folder / "link.txt", outside)

    with pytest.raises(SandboxError, match="links outside the folder"):
        describe_files(folder)
    with (
        pytest.raises(SandboxError, match="links outside the folder"),
        fresh_copy(folder),
    ):
        pass


def test_a_linked_folder_outside_is_refused(folder, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "secret.txt").write_text("not practice data", encoding="utf-8")
    _link(folder / "linked", outside, target_is_directory=True)

    with (
        pytest.raises(SandboxError, match="links outside the folder"),
        fresh_copy(folder),
    ):
        pass


def test_a_link_to_another_file_in_the_folder_is_fine(folder):
    _link(folder / "copy.txt", folder / "notes" / "draft.txt")

    assert "File copy.txt:\nbuy milk" in describe_files(folder)
    with fresh_copy(folder) as copy:
        assert (copy / "copy.txt").read_text("utf-8") == "buy milk"


def test_a_broken_link_is_refused(folder):
    _link(folder / "gone.txt", folder / "nope.txt")

    with pytest.raises(SandboxError, match="broken link"):
        describe_files(folder)


def test_describe_files_refuses_a_folder_that_is_too_big(folder):
    for number in range(3):
        (folder / f"{number}.txt").write_text("x" * 20_000, encoding="utf-8")

    with pytest.raises(SandboxError, match="too much in it"):
        describe_files(folder)
