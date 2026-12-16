"""Tests for the bundled-FFmpeg guard in scripts/build_exe.py.

The PyInstaller spec bundles bin\\ffmpeg.exe/bin\\ffprobe.exe only when
they exist, which once shipped an EXE with no FFmpeg at all. The build
script must now refuse (without invoking PyInstaller) unless the
binaries are in bin\\, --allow-no-ffmpeg is passed, or
--copy-ffmpeg-from stages them for the build and cleans bin\\ afterwards.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "talib_build_exe", ROOT / "scripts" / "build_exe.py"
)
build_exe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_exe)


def _fake_ffmpeg_dir(tmp_path: Path) -> Path:
    source = tmp_path / "ffmpeg-9.1" / "bin"
    source.mkdir(parents=True)
    (source / "ffmpeg.exe").write_bytes(b"fake ffmpeg")
    (source / "ffprobe.exe").write_bytes(b"fake ffprobe")
    return source


def _bin(tmp_path: Path) -> Path:
    directory = tmp_path / "bin"
    directory.mkdir()
    (directory / ".gitkeep").write_text("", encoding="utf-8")
    return directory


class _Recorder:
    def __init__(self, result: bool = True):
        self.called = False
        self.result = result

    def __call__(self) -> bool:
        self.called = True
        return self.result


def test_missing_bundled_lists_both_when_bin_empty(tmp_path):
    assert build_exe.missing_bundled(_bin(tmp_path)) == [
        "ffmpeg.exe",
        "ffprobe.exe",
    ]


def test_missing_bundled_lists_only_the_absent_one(tmp_path):
    directory = _bin(tmp_path)
    (directory / "ffmpeg.exe").write_bytes(b"x")
    assert build_exe.missing_bundled(directory) == ["ffprobe.exe"]


def test_build_refused_without_ffmpeg_and_pyinstaller_never_runs(tmp_path, capsys):
    recorder = _Recorder()
    ok = build_exe.build_windows_exe(bin_dir=_bin(tmp_path), build_fn=recorder)
    assert ok is False
    assert recorder.called is False
    err = capsys.readouterr().err
    assert "bundled ffmpeg missing" in err
    assert "ffmpeg.exe" in err and "ffprobe.exe" in err
    assert "--allow-no-ffmpeg" in err


def test_allow_no_ffmpeg_builds_anyway(tmp_path):
    recorder = _Recorder()
    ok = build_exe.build_windows_exe(
        allow_no_ffmpeg=True, bin_dir=_bin(tmp_path), build_fn=recorder
    )
    assert ok is True
    assert recorder.called is True


def test_binaries_already_present_build_normally(tmp_path):
    directory = _bin(tmp_path)
    (directory / "ffmpeg.exe").write_bytes(b"x")
    (directory / "ffprobe.exe").write_bytes(b"y")
    recorder = _Recorder()
    assert build_exe.build_windows_exe(bin_dir=directory, build_fn=recorder)
    assert recorder.called is True
    # pre-existing files are not cleaned away
    assert (directory / "ffmpeg.exe").is_file()
    assert (directory / "ffprobe.exe").is_file()


def test_copy_from_stages_for_build_then_cleans_bin(tmp_path):
    directory = _bin(tmp_path)
    source = _fake_ffmpeg_dir(tmp_path)
    during = {}

    def fake_build() -> bool:
        during["ffmpeg"] = (directory / "ffmpeg.exe").is_file()
        during["ffprobe"] = (directory / "ffprobe.exe").is_file()
        return True

    ok = build_exe.build_windows_exe(
        copy_from=source, bin_dir=directory, build_fn=fake_build
    )
    assert ok is True
    assert during == {"ffmpeg": True, "ffprobe": True}
    # bin\ is back to its previous state: only .gitkeep remains
    assert sorted(p.name for p in directory.iterdir()) == [".gitkeep"]


def test_copy_from_cleans_bin_even_when_build_fails(tmp_path):
    directory = _bin(tmp_path)
    source = _fake_ffmpeg_dir(tmp_path)
    ok = build_exe.build_windows_exe(
        copy_from=source,
        bin_dir=directory,
        build_fn=_Recorder(result=False),
    )
    assert ok is False
    assert sorted(p.name for p in directory.iterdir()) == [".gitkeep"]


def test_copy_from_accepts_ffmpeg_exe_file_and_package_root(tmp_path):
    directory = _bin(tmp_path)
    source = _fake_ffmpeg_dir(tmp_path)
    build_exe.copy_ffmpeg_from(source / "ffmpeg.exe", directory)
    assert (directory / "ffmpeg.exe").is_file()
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        (directory / name).unlink()
    # parent of bin\ (winget package layout) also resolves
    build_exe.copy_ffmpeg_from(source.parent, directory)
    assert (directory / "ffprobe.exe").is_file()


def test_copy_from_incomplete_source_refuses_and_copies_nothing(tmp_path):
    directory = _bin(tmp_path)
    source = tmp_path / "partial"
    source.mkdir()
    (source / "ffmpeg.exe").write_bytes(b"x")  # ffprobe.exe missing
    recorder = _Recorder()
    ok = build_exe.build_windows_exe(
        copy_from=source, bin_dir=directory, build_fn=recorder
    )
    assert ok is False
    assert recorder.called is False
    assert sorted(p.name for p in directory.iterdir()) == [".gitkeep"]


def test_copy_from_keeps_preexisting_bin_files(tmp_path):
    directory = _bin(tmp_path)
    (directory / "ffmpeg.exe").write_bytes(b"original")
    source = _fake_ffmpeg_dir(tmp_path)
    ok = build_exe.build_windows_exe(
        copy_from=source,
        bin_dir=directory,
        build_fn=_Recorder(),
    )
    assert ok is True
    # pre-existing ffmpeg.exe neither overwritten nor deleted;
    # only the newly copied ffprobe.exe was cleaned back out
    assert (directory / "ffmpeg.exe").read_bytes() == b"original"
    assert not (directory / "ffprobe.exe").exists()


def test_copy_from_missing_source_path_refuses(tmp_path):
    recorder = _Recorder()
    ok = build_exe.build_windows_exe(
        copy_from=tmp_path / "nahin hai",
        bin_dir=_bin(tmp_path),
        build_fn=recorder,
    )
    assert ok is False
    assert recorder.called is False


def test_resolve_ffmpeg_source_rejects_wrong_file(tmp_path):
    bogus = tmp_path / "vlc.exe"
    bogus.write_bytes(b"x")
    with pytest.raises(ValueError):
        build_exe.resolve_ffmpeg_source(bogus)


def test_main_default_refuses_without_bundled_ffmpeg(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(build_exe, "BIN_DIR", _bin(tmp_path))
    recorder = _Recorder()
    assert build_exe.main([], build_fn=recorder) == 1
    assert recorder.called is False
    assert "bundled ffmpeg missing" in capsys.readouterr().err


def test_main_allow_no_ffmpeg_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(build_exe, "BIN_DIR", _bin(tmp_path))
    recorder = _Recorder()
    assert build_exe.main(["--allow-no-ffmpeg"], build_fn=recorder) == 0
    assert recorder.called is True


def test_main_copy_ffmpeg_from_flag(tmp_path, monkeypatch):
    directory = _bin(tmp_path)
    monkeypatch.setattr(build_exe, "BIN_DIR", directory)
    recorder = _Recorder()
    source = _fake_ffmpeg_dir(tmp_path)
    rc = build_exe.main(
        ["--copy-ffmpeg-from", str(source)], build_fn=recorder
    )
    assert rc == 0
    assert recorder.called is True
    assert sorted(p.name for p in directory.iterdir()) == [".gitkeep"]
