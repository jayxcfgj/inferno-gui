# Network-Audio Fork Production Guide

This guide covers installing and running Inferno GUI from `main`, which manages the `network-audio/inferno` fork (branch `dev`) and keeps PipeWire node creation under GUI control.

## Fresh install

```bash
git clone https://github.com/jayxcfgj/inferno-gui.git
cd inferno-gui
sudo ./install_inferno.sh
```

## Existing checkout

```bash
git fetch origin
git checkout main
git pull --ff-only
sudo ./install_inferno.sh
```

## Verify the installation

Check that the ALSA plugin symlink points to the release build:

```bash
readlink -f /usr/lib/x86_64-linux-gnu/alsa-lib/libasound_module_pcm_inferno.so
```

The output must be the release plugin path, for example `/home/<user>/audio-inferno/inferno/target/release/libasound_module_pcm_inferno.so` (not a debug or older path).

Check the managed Inferno fork remote and commit (expected remote `network-audio/inferno`, branch `dev`):

```bash
git -C ~/audio-inferno/inferno remote -v
git -C ~/audio-inferno/inferno log -1 --oneline
```

Check the managed Statime remote and commit (expected remote `teodly/statime`, branch `inferno-dev`):

```bash
git -C ~/audio-inferno/statime remote -v
git -C ~/audio-inferno/statime log -1 --oneline
```

Check the ALSA device listing and launch the GUI:

```bash
aplay -L | grep inferno
sudo inferno-gui
```

In the GUI, open **Settings** or the **About** dialog to confirm the three build info lines:

- `GUI:` branch/commit (for example `main @ <short-sha>`)
- `Inferno:` fork repository/branch/commit with plugin mode `release` (for example `network-audio/inferno dev @ <short-sha> (release)`)
- `Statime:` repository/branch/commit (for example `teodly/statime inferno-dev @ <short-sha>`)

## Rollback to the previous release

To roll back to the previous release (v1.0.1), check out the tag and rerun the installer:

```bash
git checkout v1.0.1
sudo ./install_inferno.sh
```

This restores the older release, including its installer and GUI.

## Warnings

- **Standalone release installer:** if you download only `install_inferno.sh` (without the repository checkout), the GUI step falls back to a shallow clone of the default `main` branch — the same branch as a checkout. Use the full checkout above to get GUI build metadata.
- **Destructive installer steps:** the installer replaces the existing `inferno`, `statime`, and `gui` directories under `~/audio-inferno` and rewrites configs such as `~/.asoundrc` and the statime TOML files. Back up local changes first.
- **Preflight conflict check:** the installer aborts before changing anything if leftover `50-inferno.conf` files from the network-audio fork's own `install.sh --pipewire`/ALSA setup exist (`~/.config/pipewire/pipewire.conf.d/50-inferno.conf` or `/etc/alsa/conf.d/50-inferno.conf`). Remove them manually and restart PipeWire as printed by the installer, then rerun.
