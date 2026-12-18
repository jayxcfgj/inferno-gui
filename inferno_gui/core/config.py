"""Inferno Configuration Management.

Handles reading/writing inferno ALSA config (~/.asoundrc) and statime TOML configs.
"""

import logging
import os
import re
from pathlib import Path
from typing import Optional, Dict, Any
try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib
import tomli_w

logger = logging.getLogger(__name__)


class InfernoConfigError(Exception):
    """Configuration error."""
    pass


class InfernoConfig:
    """Manages inferno ALSA plugin configuration (.asoundrc)."""
    
    DEFAULT_CONFIG = {
        'name': 'Inferno',
        'sample_rate': 48000,
        'tx_channels': 24,
        'rx_channels': 24,
        'rx_latency_ns': 10_000_000,
        'tx_latency_ns': 10_000_000,
        'bind_ip': '',
        'device_name': 'Inferno',
    }
    
    def __init__(self, config_path: Optional[str] = None):
        self.config_path = config_path or get_actual_user_home() / ".asoundrc"
        self._data = self.DEFAULT_CONFIG.copy()
        self._loaded = False
    
    def load(self) -> bool:
        """Load configuration from .asoundrc. Returns True if loaded, False if not found."""
        if not os.path.exists(self.config_path):
            return False
        
        try:
            with open(self.config_path, 'r') as f:
                content = f.read()
            
            # Parse the inferno pcm block
            self._parse_asoundrc(content)
            self._loaded = True
            return True
        except Exception as e:
            raise InfernoConfigError(f"Failed to parse {self.config_path}: {e}")
    
    def _parse_asoundrc(self, content: str):
        """Parse inferno pcm block from .asoundrc."""
        # Find pcm.inferno block
        pcm_match = re.search(r'pcm\.inferno\s*\{([^}]+)\}', content, re.DOTALL)
        if not pcm_match:
            return
        
        block = pcm_match.group(1)
        
        # Extract key-value pairs
        patterns = {
            'name': r'NAME\s+"([^"]+)"',
            'sample_rate': r'SAMPLE_RATE\s+"([^"]+)"',
            'tx_channels': r'TX_CHANNELS\s+(\d+)',
            'rx_channels': r'RX_CHANNELS\s+(\d+)',
            'rx_latency_ns': r'RX_LATENCY_NS\s+([^\n]*)',
            'tx_latency_ns': r'TX_LATENCY_NS\s+([^\n]*)',
            'bind_ip': r'BIND_IP\s+"([^"]+)"',
        }
        
        for key, pattern in patterns.items():
            match = re.search(pattern, block)
            if match:
                value = match.group(1)
                if key in ('sample_rate', 'tx_channels', 'rx_channels'):
                    self._data[key] = int(value)
                elif key in ('rx_latency_ns', 'tx_latency_ns'):
                    # Integer nanoseconds; malformed values (non-integer
                    # text, empty, floats) keep the 10 ms default rather
                    # than raising — Inferno falls back the same way.
                    try:
                        self._data[key] = int(value.strip())
                    except ValueError:
                        pass
                else:
                    self._data[key] = value
    
    def save(self, backup: bool = True):
        """Save configuration to .asoundrc."""
        from inferno_gui.core.ownership import chown_to_invoking_user
        if backup and os.path.exists(self.config_path):
            backup_path = self.config_path.with_suffix(self.config_path.suffix + '.bak')
            os.rename(self.config_path, backup_path)
            # A pre-existing root-owned file keeps its ownership through
            # the rename; hand the backup back too.
            chown_to_invoking_user(backup_path)
        
        content = self._generate_asoundrc()
        with open(self.config_path, 'w') as f:
            f.write(content)
        # Running under sudo the file lands root-owned; hand it back to
        # the user the GUI was launched for.
        chown_to_invoking_user(self.config_path)
        self._loaded = True
    
    def _generate_asoundrc(self) -> str:
        """Generate .asoundrc content."""
        return f'''pcm.inferno {{
    type inferno

    NAME "{self._data['name']}"
    SAMPLE_RATE "{self._data['sample_rate']}"

    TX_CHANNELS {self._data['tx_channels']}
    RX_CHANNELS {self._data['rx_channels']}

    RX_LATENCY_NS {self._data['rx_latency_ns']}
    TX_LATENCY_NS {self._data['tx_latency_ns']}

    BIND_IP "{self._data['bind_ip']}"

    hint {{
        show on
        description "Inferno Dante Virtual Soundcard"
    }}
}}

'''
    
    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)
    
    def set(self, key: str, value: Any):
        if key in self._data:
            self._data[key] = value
    
    @property
    def name(self) -> str:
        return self._data['name']
    
    @property
    def sample_rate(self) -> int:
        return self._data['sample_rate']
    
    @property
    def tx_channels(self) -> int:
        return self._data['tx_channels']
    
    @property
    def rx_channels(self) -> int:
        return self._data['rx_channels']
    
    @property
    def bind_ip(self) -> str:
        return self._data['bind_ip']
    
    @property
    def device_name(self) -> str:
        return self._data.get('device_name', 'Inferno')
    
    def to_dict(self) -> Dict[str, Any]:
        return self._data.copy()


class StatimeConfig:
    """Manages statime TOML configuration files."""
    
    def __init__(self, config_path: str):
        self.config_path = config_path
        self._data: Dict[str, Any] = {}
        self._loaded = False
    
    def load(self) -> bool:
        """Load configuration from TOML file."""
        if not os.path.exists(self.config_path):
            return False
        
        try:
            with open(self.config_path, 'rb') as f:
                self._data = tomllib.load(f)
            self._loaded = True
            return True
        except Exception as e:
            raise InfernoConfigError(f"Failed to parse {self.config_path}: {e}")
    
    def save(self):
        """Save configuration to TOML file."""
        with open(self.config_path, 'wb') as f:
            tomli_w.dump(self._data, f)
        # Running under sudo the file lands root-owned; hand it back to
        # the user the GUI was launched for.
        from inferno_gui.core.ownership import chown_to_invoking_user
        chown_to_invoking_user(self.config_path)
        self._loaded = True
    
    def get(self, key: str, default: Any = None) -> Any:
        """Get value using dot notation (e.g., 'global.interface')."""
        parts = key.split('.')
        data = self._data
        for part in parts:
            if isinstance(data, dict) and part in data:
                data = data[part]
            else:
                return default
        return data
    
    def set(self, key: str, value: Any):
        """Set value using dot notation. Supports array indices like 'port[0].sync_interval'."""
        parts = key.split('.')
        data = self._data
        for i, part in enumerate(parts[:-1]):
            # Handle array index notation like 'port[0]'
            if '[' in part and ']' in part:
                base = part[:part.index('[')]
                idx = int(part[part.index('[')+1:part.index(']')])
                if base not in data:
                    data[base] = []
                # Ensure list is long enough
                while len(data[base]) <= idx:
                    data[base].append({})
                data = data[base][idx]
            else:
                if part not in data:
                    data[part] = {}
                data = data[part]
        data[parts[-1]] = value
    
    def set_interface(self, interface: str):
        """Set the network interface in the config."""
        prefix = detect_statime_section_prefix(self)
        # Try to find and update interface in [[port]] array first
        ports = self._data.get('port')
        if isinstance(ports, list):
            for port in ports:
                if isinstance(port, dict) and 'interface' in port:
                    port['interface'] = interface
                    return
            if (prefix == '' and ports and isinstance(ports[0], dict)
                    and 'interface' not in ports[0]):
                ports[0]['interface'] = interface
                return
        # Fallback: try common locations
        for key in ('global.interface', 'interface', 'port.interface'):
            if self.get(key) is not None:
                self.set(key, interface)
                return
        if prefix == 'global.':
            self.set('global.interface', interface)
        else:
            self.set('interface', interface)
    
    def get_interface(self) -> Optional[str]:
        """Get the configured network interface."""
        # Check [[port]] array first (PTPv2 format)
        ports = self._data.get('port')
        if isinstance(ports, list):
            for port in ports:
                if isinstance(port, dict) and 'interface' in port:
                    return port['interface']
        # Fallback: try common locations
        for key in ('global.interface', 'interface', 'port.interface'):
            val = self.get(key)
            if val:
                return val
        return None


def detect_statime_section_prefix(cfg: StatimeConfig) -> str | None:
    """Detect whether a statime config stores global keys at top level or under [global].

    Returns 'global.' for legacy [global] configs, '' for flat configs
    (top-level domain/loglevel or a [[port]] array), and None for
    unrecognized/unrelated shapes.
    """
    if isinstance(cfg.get('global'), dict):
        return 'global.'
    if cfg.get('domain') is not None or cfg.get('loglevel') is not None:
        return ''
    if isinstance(cfg.get('port'), list):
        return ''
    return None


def apply_statime_role_settings(cfg: StatimeConfig, *, slave_only: bool,
                                priority1: int | None = None) -> bool:
    """Set the canonical slave-only/priority1 keys on a loaded statime config.

    Uses the flat or legacy [global] layout detected by
    detect_statime_section_prefix(). priority1 is only written when not None.
    Returns False for unrecognized/unrelated config shapes, leaving the
    in-memory config unchanged. Never reads or writes the file itself.
    """
    prefix = detect_statime_section_prefix(cfg)
    if prefix is None:
        return False
    cfg.set(f'{prefix}slave-only', bool(slave_only))
    if priority1 is not None:
        cfg.set(f'{prefix}priority1', priority1)
    return True


def get_available_interfaces() -> list:
    """Get list of available network interfaces (excluding loopback)."""
    import subprocess
    try:
        result = subprocess.run(['ip', 'link', 'show'], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            interfaces = re.findall(r'^\d+: (\w+):', result.stdout, re.MULTILINE)
            return [iface for iface in interfaces if iface != 'lo']
    except Exception:
        pass
    return []


def get_interface_ip(interface: str) -> Optional[str]:
    """Get IP address for an interface."""
    import subprocess
    try:
        result = subprocess.run(['ip', '-br', 'addr', 'show', interface], 
                              capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            parts = result.stdout.strip().split()
            if len(parts) >= 3:
                ip_cidr = parts[2]
                return ip_cidr.split('/')[0]
    except Exception:
        pass
    return None


def sync_bind_ip(interface: Optional[str],
                 config: Optional[InfernoConfig] = None) -> bool:
    """Keep BIND_IP in ~/.asoundrc pinned to the interface's current IP.

    Production fix (user field report): after switching the NIC to
    DHCP the interface got a new IP; the GUI displayed it correctly
    (live read via get_interface_ip) but .asoundrc still held the old
    static BIND_IP, so Dante never connected — re-selecting the NIC and
    saving did not help because save_settings never derived bind_ip
    from the interface.  bind_ip is a leftover from an era when the
    settings tab had an explicit IP field; it now always follows the
    selected NIC.

    The helper lives in core/config.py (not the settings tab) because
    it is called from both UI tabs:
    - settings_tab.save_settings(), before persisting the config;
    - the settings tab's genuine user interface-selection change
      (programmatic restores are guarded there and stay silent);
    - the control tab's PTP start, which covers a DHCP change that
      happened while the GUI was closed (silent, log line only).

    Behavior:
    - no interface given -> nothing to sync, no write;
    - interface has no usable IP -> keep the stored value, log a
      warning, no write;
    - current IP equals the stored BIND_IP -> no write;
    - otherwise set the pending config's bind_ip, write the .asoundrc
      and log "Updated BIND_IP in ~/.asoundrc: <old> -> <new>".  The
      write goes through InfernoConfig.save(), so under sudo the file
      (and its .bak) is handed back to the invoking user.

    Returns True iff the .asoundrc was rewritten.
    """
    if not interface:
        return False
    if config is None:
        config = InfernoConfig()
        try:
            config.load()
        except InfernoConfigError as exc:
            logger.warning(
                "Could not parse %s (%s) — BIND_IP not synced",
                config.config_path, exc)
            return False
    old_ip = config.bind_ip
    new_ip = get_interface_ip(interface)
    if not new_ip:
        logger.warning(
            "interface %s has no IP — keeping BIND_IP %s",
            interface, old_ip)
        return False
    if new_ip == old_ip:
        return False
    config.set('bind_ip', new_ip)
    config.save()
    logger.info("Updated BIND_IP in ~/.asoundrc: %s -> %s", old_ip, new_ip)
    return True


def get_actual_user_home() -> Path:
    """Get the actual user's home directory, not root's when running with sudo.
    
    Uses SUDO_USER environment variable (set when running with sudo) to find
    the real user's home directory, matching the install script behavior.
    """
    import os
    import pwd
    # Check SUDO_USER first (set when running with sudo)
    sudo_user = os.environ.get('SUDO_USER')
    if sudo_user and sudo_user != 'root':
        try:
            return Path(pwd.getpwnam(sudo_user).pw_dir)
        except KeyError:
            pass
    # Fallback to current user
    try:
        return Path(pwd.getpwnam(os.getlogin()).pw_dir)
    except Exception:
        pass
    # Ultimate fallback
    return Path.home()


def get_work_dir() -> Path:
    """Get the inferno working directory."""
    return get_actual_user_home() / 'audio-inferno'


def get_statime_dir() -> Path:
    return get_work_dir() / 'statime'


def get_inferno_dir() -> Path:
    return get_work_dir() / 'inferno'


def get_default_statime_config(ptp_version: str = 'v2') -> Path:
    """Get default statime config path for PTP version."""
    statime_dir = get_statime_dir()
    if ptp_version == 'v1':
        return statime_dir / 'inferno-ptpv1.toml'
    return statime_dir / 'inferno-ptpv2.toml'


def get_statime_binary() -> Path:
    return get_statime_dir() / 'target' / 'debug' / 'statime'


def get_inferno_plugin() -> Path:
    """Get the built ALSA plugin path, preferring a release build.

    The installer builds the plugin in release mode; older/manual builds
    left it in debug. The debug path stays the fallback so the settings
    status can still report "not built" when neither exists.
    """
    inferno_dir = get_inferno_dir()
    release_plugin = inferno_dir / 'target' / 'release' / 'libasound_module_pcm_inferno.so'
    if release_plugin.exists():
        return release_plugin
    return inferno_dir / 'target' / 'debug' / 'libasound_module_pcm_inferno.so'
