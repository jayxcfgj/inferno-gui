"""Tests for the shared statime role/priority config helpers."""
try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib

from inferno_gui.core.config import (
    StatimeConfig,
    apply_statime_role_settings,
    detect_statime_section_prefix,
)


def _load(path):
    cfg = StatimeConfig(str(path))
    assert cfg.load() is True
    return cfg


def test_flat_array_config_gets_top_level_keys(tmp_path):
    path = tmp_path / "inferno-ptpv2.toml"
    path.write_text(
        'domain = 0\n'
        'loglevel = "trace"\n'
        'priority1 = 200\n'
        'unrelated_key = "keep"\n'
        '\n'
        '[[port]]\n'
        'interface = "eth0"\n'
    )
    cfg = _load(path)
    assert apply_statime_role_settings(cfg, slave_only=False, priority1=42) is True
    cfg.save()

    data = tomllib.loads(path.read_text())
    assert data["slave-only"] is False
    assert data["priority1"] == 42
    assert "global" not in data
    assert data["domain"] == 0
    assert data["loglevel"] == "trace"
    assert data["unrelated_key"] == "keep"
    assert data["port"][0]["interface"] == "eth0"


def test_flat_config_without_priority_leaves_priority_untouched(tmp_path):
    path = tmp_path / "inferno-ptpv2.toml"
    path.write_text(
        'domain = 0\n'
        'priority1 = 200\n'
        '[[port]]\n'
        'interface = "eth0"\n'
    )
    cfg = _load(path)
    assert apply_statime_role_settings(cfg, slave_only=True) is True
    cfg.save()

    data = tomllib.loads(path.read_text())
    assert data["slave-only"] is True
    assert data["priority1"] == 200


def test_legacy_global_config_uses_canonical_keys(tmp_path):
    path = tmp_path / "inferno-ptpv2.toml"
    path.write_text(
        '[global]\n'
        'domain = 0\n'
        'log_level = "trace"\n'
        'interface = "eth0"\n'
    )
    cfg = _load(path)
    assert apply_statime_role_settings(cfg, slave_only=True, priority1=42) is True
    cfg.save()

    data = tomllib.loads(path.read_text())
    assert data["global"]["slave-only"] is True
    assert data["global"]["priority1"] == 42
    assert "slave-only" not in data
    assert "priority1" not in data
    assert data["global"]["domain"] == 0
    assert data["global"]["log_level"] == "trace"
    assert data["global"]["interface"] == "eth0"


def test_unrelated_malformed_config_is_skipped(tmp_path):
    path = tmp_path / "inferno-ptpv2.toml"
    path.write_text('foo = "bar"\n')
    cfg = _load(path)

    assert detect_statime_section_prefix(cfg) is None
    assert apply_statime_role_settings(cfg, slave_only=True, priority1=42) is False
    assert cfg.get("slave-only") is None
    assert cfg.get("priority1") is None

    data = tomllib.loads(path.read_text())
    assert "global" not in data
    assert "slave-only" not in data
    assert "priority1" not in data
    assert data["foo"] == "bar"


def test_missing_file_returns_false_and_is_not_created(tmp_path):
    path = tmp_path / "inferno-ptpv2.toml"
    cfg = StatimeConfig(str(path))
    assert cfg.load() is False
    # Role writes are skipped when load() returns False; the helper is not
    # called and the missing config must not be created.
    assert not path.exists()


def test_set_interface_populates_first_flat_port_without_interface(tmp_path):
    path = tmp_path / "flat-port.toml"
    path.write_text('[[port]]\nsync-interval = 0\n')
    cfg = _load(path)

    cfg.set_interface("eth1")

    assert cfg.get("port")[0]["interface"] == "eth1"
    assert cfg.get("global.interface") is None
    assert cfg.get("interface") is None


def test_set_interface_defaults_to_top_level_for_flat_config(tmp_path):
    path = tmp_path / "flat-domain.toml"
    path.write_text("domain = 0\n")
    cfg = _load(path)

    cfg.set_interface("eth1")

    assert cfg.get("interface") == "eth1"
    assert cfg.get("global.interface") is None


def test_detect_prefix_recognizes_flat_and_legacy(tmp_path):
    flat_domain = tmp_path / "flat-domain.toml"
    flat_domain.write_text("domain = 0\n")
    assert detect_statime_section_prefix(_load(flat_domain)) == ""

    port_array = tmp_path / "port-array.toml"
    port_array.write_text('[[port]]\ninterface = "eth0"\n')
    assert detect_statime_section_prefix(_load(port_array)) == ""

    legacy_global = tmp_path / "legacy-global.toml"
    legacy_global.write_text("[global]\ndomain = 0\n")
    assert detect_statime_section_prefix(_load(legacy_global)) == "global."

    scalar_port = tmp_path / "scalar-port.toml"
    scalar_port.write_text("port = 7\n")
    assert detect_statime_section_prefix(_load(scalar_port)) is None
