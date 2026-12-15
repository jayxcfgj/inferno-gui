"""get_inferno_plugin(): release build preferred, debug path as fallback.

The installer builds the ALSA plugin in release mode; the GUI must find
that build, while older debug builds and the "not built" status keep
working. All tests use pytest tmp dirs, never the real home.
"""
from inferno_gui.core import config

PLUGIN_NAME = "libasound_module_pcm_inferno.so"


def _make_plugin(base, mode: str):
    path = base / "target" / mode / PLUGIN_NAME
    path.parent.mkdir(parents=True)
    path.write_bytes(b"")
    return path


def test_release_plugin_preferred_even_if_debug_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "get_inferno_dir", lambda: tmp_path)
    release = _make_plugin(tmp_path, "release")
    _make_plugin(tmp_path, "debug")
    assert config.get_inferno_plugin() == release


def test_debug_plugin_used_when_release_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "get_inferno_dir", lambda: tmp_path)
    debug = _make_plugin(tmp_path, "debug")
    assert config.get_inferno_plugin() == debug


def test_debug_path_returned_when_neither_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "get_inferno_dir", lambda: tmp_path)
    plugin = config.get_inferno_plugin()
    assert plugin == tmp_path / "target" / "debug" / PLUGIN_NAME
    assert plugin.name == PLUGIN_NAME
    assert "release" not in plugin.parts
