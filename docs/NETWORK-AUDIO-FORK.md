# Network-Audio Fork Production Guide

This guide covers installing and running the `network-audio-fork` branch of Inferno GUI, which manages the `network-audio/inferno` fork (branch `dev`) and keeps PipeWire node creation under GUI control.

## Fresh install

```bash
git clone -b network-audio-fork https://github.com/jayxcfgj/inferno-gui.git
cd inferno-gui
sudo ./install_inferno.sh
```

## Existing checkout

```bash
git fetch origin
git checkout network-audio-fork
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

Check the ALSA device listing and launch the GUI:

```bash
aplay -L | grep inferno
sudo inferno-gui
```

In the GUI, open **Settings** or the **About** dialog to confirm the build info lines: the GUI branch/commit (for example `network-audio-fork @ <short-sha>`) and the Inferno fork repository/branch/commit with plugin mode `release`.

## Rollback to main

To roll back to the older GUI installer on `main`, check out `main` and rerun the installer:

```bash
git checkout main
sudo ./install_inferno.sh
```

## Warnings

- **Standalone release installer:** if you download only `install_inferno.sh` (without the repository checkout), the GUI step falls back to a shallow clone of the default `main` branch of the GUI repository. Use the full `network-audio-fork` checkout above to get the fork-specific GUI and build metadata.
- **Destructive installer steps:** the installer replaces the existing `inferno`, `statime`, and `gui` directories under `~/audio-inferno` and rewrites configs such as `~/.asoundrc` and the statime TOML files. Back up local changes first.
- **Preflight conflict check:** the installer aborts before changing anything if leftover `50-inferno.conf` files from the network-audio fork's own `install.sh --pipewire`/ALSA setup exist (`~/.config/pipewire/pipewire.conf.d/50-inferno.conf` or `/etc/alsa/conf.d/50-inferno.conf`). Remove them manually and restart PipeWire as printed by the installer, then rerun.
