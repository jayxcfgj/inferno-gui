# Inferno GUI

A Linux desktop application for easy installing and managing **Inferno** – an unofficial Dante virtual soundcard for Linux using PipeWire.

## Features

- **Installation script**: easy installation
- **PTP Clock Control**: Start/stop statime (PTPv1/PTPv2) with live filtered log output
- **Interface Selection**: Dropdown with available network interfaces and IP display
- **Audio Configuration**: Sample rate, TX/RX channels, device name, bind IP
- **Real-time Status**: Sync traffic light (green ≤200ns, yellow ≤1000ns, red) with offset/frequency display; the window/taskbar and tray icon follow the sync state (green = locked, yellow = syncing, black = uncalibrated/stopped)
- **Log Filtering**: Reduces verbose statime output to ~1 line/second with key metrics (state shown as it is displayed, e.g. "Locked" or "Uncalibrated")
- **System Tray**: Minimize to tray, quick start/stop from tray menu
- **NetAudio Integration**: One-click launch of Dante web routing interface
- **Automatic PipeWire node creation**: Once PTP is locked, the GUI creates the Inferno sink and source nodes inside PipeWire, so audio routing happens within the PipeWire graph (e.g. via qpwgraph)
- **Settings Persistence**: Remembers interface, PTP version, audio parameters
- **About Dialog**: Credits for Inferno/statime (by teodly) and GUI (MIT licensed)

## Screenshots

![installer](assets/installer.png)
![main](assets/inferno-gui-main.png)
![settings](assets/inferno-gui-settings-tab.png)


## Requirements

| Component | Version | Purpose |
|-----------|---------|---------|
| Python | ≥ 3.10 | Runtime |
| PyQt6 | ≥ 6.5 | GUI Framework |
| PipeWire | ≥ 1.4.11 | Audio backend |
| statime | (built from source) | PTP/IEEE 1588 daemon |
| inferno | built from source (`network-audio/inferno`, branch `dev`) | ALSA plugin for Dante |
| linuxptp tools | Optional | ptp4l alternative |

> **Installation script requirements:** Debian/Ubuntu-based (Linux Mint tested). Uses `apt` package manager and Debian-style library paths.

## Installation

### Supported Distributions

> ⚠️ **Note:** The installation script (`install_inferno.sh`) is designed for **Debian/Ubuntu-based distributions** (tested on **Linux Mint**). It uses `apt` for package management and assumes Debian-style paths (e.g., `/usr/lib/x86_64-linux-gnu/alsa-lib/`). For other distributions (Arch, Fedora, openSUSE, etc.), you'll need to adapt the package names and paths manually.

### 1. Install Inferno & statime (one-time)

Run the provided installation script:

```bash
sudo ./install_inferno.sh
```

> **Why our Inferno fork is used:** the installer clones the NetAudio organisation's fork, [network-audio/inferno](https://github.com/network-audio/inferno) (branch `dev`), instead of `jayxcfgj/inferno` (branch `fix/arc-rx-paging-netaudio`). It is a fork of [teodly/inferno](https://github.com/teodly/inferno) that contains the NetAudio/ARC fixes – legacy ARC channel pages ≤ 16 entries, channel lists independent of a running receiver, reliable subscription replies, hardened control protocol – plus extensive upstream changes. It also improves `usrvclock`/clock handling and offers an optional built-in PTPv1 implementation. PTP accuracy is unchanged: statime still comes from teodly's `inferno-dev` fork. The installer clones recursively because the fork vendors `usrvclock-rs`, `alsa-sys-all` and `searchfire`, and builds the ALSA plugin in release mode (`cargo build --release -p alsa_pcm_inferno`).
>
> **PipeWire stays under GUI control:** the GUI remains the only PipeWire node manager and creates the Inferno sink/source nodes when PTP starts. Do **not** use the fork's own `install.sh --pipewire` or its `50-inferno.conf` files (`~/.config/pipewire/pipewire.conf.d/50-inferno.conf`, `/etc/alsa/conf.d/50-inferno.conf`); they would conflict with the GUI-managed nodes. The installer aborts if these leftovers are found and prints cleanup instructions.
>
> **Branch note:** `main` is now the network-audio fork (previously a separate `network-audio-fork` branch). To roll back to the previous release, run `git checkout v1.0.1` and rerun the installer. The **Settings** tab and the **About** dialog show the GUI, Inferno and Statime build info so you can confirm which builds are running. For fresh-install, verification, rollback, and warning details, see the [network-audio fork production guide](docs/NETWORK-AUDIO-FORK.md).

**AES67 note:** Inferno implements the Dante protocol; it does not implement native AES67 streaming/multicast flows. AES67 interoperability works only indirectly when an AES67-enabled Dante device is present in the Dante network (PTPv2 is typically required).

This script will:
- Update system and install dependencies
- Build PipeWire ≥ 1.4.11 if needed
- Install Rust toolchain
- Build statime and inferno from source (inferno ALSA plugin in release mode)
- Configure network interface for PTP
- Set up ALSA plugin and PipeWire integration
- Optionally install netaudio, Cable, and Millisecond

**Test mode** (dry-run, no system changes):
```bash
./install_inferno.sh --test-mode
```

### 2. Install the GUI

```bash
cd inferno-gui
pip install -e .
```

Or run directly:
```bash
sudo python3 -m inferno_gui
```

## Usage

1. **Launch the GUI** (requires root for PTP hardware timestamping):
   ```bash
   sudo inferno-gui
   # or
   sudo python3 -m inferno_gui
   ```

2. **Configure Settings** (Settings tab):
   - Select your Dante network interface
   - Choose PTP version (v1 or v2)
   - Set audio parameters (sample rate, channels)
   - Save configuration

3. **Start PTP** (Control tab):
   - Click **START PTP** to launch statime
   - Watch the sync indicator: green = locked (≤200ns), yellow = syncing (≤1000ns), red = uncalibrated (>1000ns); the tray icon mirrors this (green/yellow/black)
   - View filtered log output (1 line/sec with offset/freq/state)

4. **Use Inferno**:
   - Once PTP is synced ("Locked"), the GUI automatically creates the **Inferno sink** and **Inferno source** nodes inside PipeWire
   - Route audio within PipeWire: connect the Inferno nodes to your audio software using any PipeWire patchbay (e.g. **qpwgraph**, launchable from the Control tab)
   - Dante-side routing (which Dante device talks to Inferno) via **NetAudio Web UI** (button in Control tab or tray menu)

5. **System Tray**:
   - Close window → minimizes to tray (PTP keeps running)
   - Double-click tray icon → show window
   - Right-click tray → quick Start/Stop PTP, open NetAudio, quit

## Configuration Files

| File | Purpose |
|------|---------|
| `~/.asoundrc` | Inferno ALSA plugin configuration |
| `~/audio-inferno/statime/inferno-ptpv1.toml` | statime PTPv1 config |
| `~/audio-inferno/statime/inferno-ptpv2.toml` | statime PTPv2 config |
| `~/.config/systemd/user/pipewire.service.d/override.conf` | PipeWire @clock override |

## Architecture

Following the **Sync67** design principles:
- **Strict separation** of GUI and functionality (core/ vs ui/)
- **PyQt6** with modern styling (dark theme)
- **QProcess** for subprocess management
- **QSettings** for persistent configuration
- **Log parsing** with filtering (1 line/sec summary)
- **System tray** integration for background operation

## Notes
The app was made with heavy usage of various LLMs.

## Credits

- **Inferno & statime**: by [teodly](https://github.com/teodly) – the core audio/PTP implementation
- **NetAudio fork**: [network-audio/inferno](https://github.com/network-audio/inferno) by the NetAudio organisation – NetAudio/ARC fixes and upstream integration used by this installer
- **GUI**: by jayxcfgj – MIT licensed
- **Inspired by**: [Sync67](https://github.com/jayxcfgj/sync67) by jayxcfgj

## License

MIT License – see LICENSE file for details.
