import hashlib
import io
from zipfile import ZipFile

import pytest

from app import setup


def test_install_game_mod_downloads_loader_and_preserves_it(tmp_path, monkeypatch):
    binary = tmp_path / "Pal/Binaries/Win64"
    binary.mkdir(parents=True)
    (binary / "Palworld-Win64-Shipping.exe").touch()
    archive = io.BytesIO()
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("dwmapi.dll", "proxy")
        bundle.writestr("ue4ss/UE4SS.dll", "loader")
    data = archive.getvalue()
    calls = []

    def download(url, timeout):
        calls.append(url)
        return io.BytesIO(data)

    monkeypatch.setattr(setup, "urlopen", download)
    monkeypatch.setattr(setup, "LOADER_SHA256", hashlib.sha256(data).hexdigest())
    setup.install_game_mod(tmp_path)
    scripts = binary / "ue4ss/Mods/PalChaos/Scripts"
    for name in ("probe.lua", "lucky_once.lua", "custom.lua"):
        (scripts / name).touch()
    setup.install_game_mod(tmp_path)
    assert not (scripts / "probe.lua").exists()
    assert not (scripts / "lucky_once.lua").exists()
    assert (scripts / "custom.lua").exists()
    assert calls == [setup.LOADER_URL]
    assert (binary / "dwmapi.dll").read_text() == "proxy"
    assert (binary / "ue4ss/Mods/PalChaos/Scripts/main.lua").is_file()


def test_bad_loader_download_leaves_install_untouched(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "urlopen", lambda *a, **kw: io.BytesIO(b"bad archive"))
    with pytest.raises(ValueError, match="checksum"):
        setup.ensure_game_loader(tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_partial_loader_is_preserved(tmp_path):
    proxy = tmp_path / "dwmapi.dll"
    proxy.write_text("existing proxy")
    with pytest.raises(ValueError, match="existing or partial loader"):
        setup.ensure_game_loader(tmp_path)
    assert list(tmp_path.iterdir()) == [proxy]
    assert proxy.read_text() == "existing proxy"
