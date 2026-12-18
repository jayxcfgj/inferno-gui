#!/bin/bash

# =============================================================================
# Inferno Installation Script
# =============================================================================
# This script automates the installation and configuration of inferno
# (a Dante virtual soundcard alternative for Linux) along with its dependencies.
#
# The script will:
# 1. Update system packages
# 2. Check/install PipeWire >= 1.4.11
# 3. Install required system packages
# 4. Install Rust toolchain
# 5. Build statime (PTP daemon) and inferno (ALSA plugin)
# 6. Configure network interface for PTP
# 7. Configure statime (PTPv1/PTPv2)
# 8. Configure inferno ALSA plugin
# 9. Configure PipeWire for inferno
# 10. Optionally install netaudio (Dante controller) and Cable (PipeWire GUI)
# 11. Optionally install Millisecond (realtime tuning tool)
#
# Usage: sudo ./install_inferno.sh [--test-mode]
#   --test-mode  : Replace system-altering commands with dry-run placeholders
# =============================================================================

set -euo pipefail

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

# Script configuration
TEST_MODE=false

# Determine actual user's home directory (handles sudo correctly)
# Use parameter expansion to avoid 'unbound variable' error with set -u
SUDO_USER_VAL="${SUDO_USER:-}"
if [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
    ACTUAL_HOME=$(getent passwd "$SUDO_USER_VAL" | cut -d: -f6 2>/dev/null || echo "$HOME")
else
    ACTUAL_HOME="$HOME"
fi

WORK_DIR="$ACTUAL_HOME/audio-inferno"
INFERNO_DIR="$WORK_DIR/inferno"
STATIME_DIR="$WORK_DIR/statime"
ALSA_PLUGIN_DIR="/usr/lib/x86_64-linux-gnu/alsa-lib"
ASOUNDRC="$ACTUAL_HOME/.asoundrc"

# Parse arguments
for arg in "$@"; do
    case $arg in
        --test-mode)
            TEST_MODE=true
            echo -e "${YELLOW}[TEST MODE] System-altering commands will be simulated${NC}"
            ;;
        --help|-h)
            echo "Usage: $0 [--test-mode]"
            echo "  --test-mode  Run in test mode (dry-run, no system changes)"
            exit 0
            ;;
        *)
            echo "Unknown option: $arg"
            exit 1
            ;;
    esac
done

# Helper functions
log_info() { echo -e "${BLUE}[INFO]${NC} $*"; }
log_success() { echo -e "${GREEN}[SUCCESS]${NC} $*"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $*"; }
log_error() { echo -e "${RED}[ERROR]${NC} $*"; }
log_step() { echo -e "\n${CYAN}==== $* ====${NC}\n"; }

run_cmd() {
    if [ "$TEST_MODE" = true ]; then
        echo -e "${YELLOW}[DRY-RUN]${NC} $*"
        return 0
    else
        log_info "Running: $*"
        bash -c "$*"
    fi
}

run_cmd_sudo() {
    if [ "$TEST_MODE" = true ]; then
        echo -e "${YELLOW}[DRY-RUN]${NC} sudo $*"
        return 0
    else
        log_info "Running (sudo): $*"
        sudo bash -c "$*"
    fi
}

run_as_user() {
    if [ "$TEST_MODE" = true ]; then
        echo -e "${YELLOW}[DRY-RUN]${NC} $*"
        return 0
    fi
    if [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
        log_info "Running as user $SUDO_USER_VAL: $*"
        sudo -H -u "$SUDO_USER_VAL" XDG_RUNTIME_DIR="/run/user/$(id -u "$SUDO_USER_VAL")" bash -c "$*"
    else
        log_info "Running: $*"
        bash -c "$*"
    fi
}

run_as_user_interactive() {
    # Interactive command run as the invoking user WITHOUT logging the raw
    # shell text — the command's own prompts/echoes are the user interface.
    if [ "$TEST_MODE" = true ]; then
        echo -e "${YELLOW}[DRY-RUN]${NC} (interactive user prompt)"
        return 0
    fi
    if [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
        sudo -H -u "$SUDO_USER_VAL" XDG_RUNTIME_DIR="/run/user/$(id -u "$SUDO_USER_VAL")" bash -c "$*"
    else
        bash -c "$*"
    fi
}

prompt_yes_no() {
    local prompt="$1"
    local default="${2:-y}"
    local response
    
    if [ "$TEST_MODE" = true ]; then
        # In test mode, always use default
        echo "$prompt [Y/n]: $default (auto-selected in test mode)" >&2
        case $default in
            [Yy]*) return 0 ;;
            [Nn]*) return 1 ;;
        esac
    fi
    
    if [ "$default" = "y" ]; then
        prompt="$prompt [Y/n]: "
    else
        prompt="$prompt [y/N]: "
    fi
    
    while true; do
        read -rp "$prompt" response
        response=${response:-$default}
        case $response in
            [Yy]*) return 0 ;;
            [Nn]*) return 1 ;;
            *) echo "Please answer yes or no." >&2 ;;
        esac
    done
}

prompt_select() {
    local prompt="$1"
    shift
    local options=("$@")
    local response
    
    if [ "$TEST_MODE" = true ]; then
        # In test mode, auto-select first option
        echo "$prompt" >&2
        for i in "${!options[@]}"; do
            echo "  $((i+1))) ${options[i]}" >&2
        done
        echo "Select option [1-${#options[@]}]: 1 (auto-selected in test mode)" >&2
        echo "${options[0]}"
        return 0
    fi
    
    echo "$prompt" >&2
    for i in "${!options[@]}"; do
        echo "  $((i+1))) ${options[i]}" >&2
    done
    
    while true; do
        read -rp "Select option [1-${#options[@]}]: " response
        if [[ "$response" =~ ^[0-9]+$ ]] && [ "$response" -ge 1 ] && [ "$response" -le "${#options[@]}" ]; then
            echo "${options[$((response-1))]}"
            return 0
        fi
        echo "Invalid selection. Please enter a number between 1 and ${#options[@]}." >&2
    done
}

prompt_input() {
    local prompt="$1"
    local default="${2:-}"
    local response
    
    if [ "$TEST_MODE" = true ]; then
        # In test mode, use default
        if [ -n "$default" ]; then
            echo "$prompt [$default]: $default (auto-selected in test mode)" >&2
            echo "$default"
        else
            echo "$prompt: (auto-skipped in test mode)" >&2
            echo ""
        fi
        return 0
    fi
    
    if [ -n "$default" ]; then
        read -rp "$prompt [$default]: " response
        echo "${response:-$default}"
    else
        read -rp "$prompt: " response
        echo "$response"
    fi
}

# =============================================================================
# MAIN INSTALLATION FLOW
# =============================================================================

# Fetch latest release info from GitHub API
fetch_latest_release() {
    local repo="$1"
    local api_url="https://api.github.com/repos/$repo/releases/latest"
    local version
    # Use python for robust JSON parsing
    version=$(curl -s "$api_url" 2>/dev/null | python3 -c "import sys, json; print(json.load(sys.stdin).get('tag_name', ''))" 2>/dev/null)
    if [ -z "$version" ]; then
        version=$(curl -s "$api_url" 2>/dev/null | python3 -c "import sys, json; print(json.load(sys.stdin).get('name', ''))" 2>/dev/null)
    fi
    echo "$version"
}

# Fetch latest release asset URL
fetch_latest_asset_url() {
    local repo="$1"
    local pattern="$2"
    local api_url="https://api.github.com/repos/$repo/releases/latest"
    local url
    # Use python for robust JSON parsing
    url=$(curl -s "$api_url" 2>/dev/null | python3 -c "
import sys, json, re
data = json.load(sys.stdin)
pattern = re.compile(r'$pattern')
for asset in data.get('assets', []):
    if pattern.search(asset.get('browser_download_url', '')):
        print(asset['browser_download_url'])
        break
" 2>/dev/null)
    echo "$url"
}

# Preflight: the network-audio fork ships its own PipeWire/ALSA setup.
# On this branch the Inferno GUI is the sole manager of the Inferno_sink/
# Inferno_source PipeWire nodes, so leftovers from the fork's install.sh
# would duplicate/conflict with the GUI setup. Abort before changing
# anything; never delete user files automatically.
preflight_check_fork_conflicts() {
    local pw_conf="$ACTUAL_HOME/.config/pipewire/pipewire.conf.d/50-inferno.conf"
    local alsa_conf="/etc/alsa/conf.d/50-inferno.conf"
    local conflicts=()

    if [ -e "$pw_conf" ] || [ -L "$pw_conf" ]; then
        conflicts+=("$pw_conf")
    fi
    if [ -e "$alsa_conf" ] || [ -L "$alsa_conf" ]; then
        conflicts+=("$alsa_conf")
    fi

    if [ ${#conflicts[@]} -eq 0 ]; then
        log_info "Preflight: no network-audio fork PipeWire/ALSA leftovers found"
        return 0
    fi

    log_error "Found leftovers from the network-audio fork's own install.sh setup:"
    local conflict
    for conflict in "${conflicts[@]}"; do
        log_error "  $conflict"
    done
    log_error "Inferno GUI is the sole manager of the PipeWire"
    log_error "nodes Inferno_sink/Inferno_source (created via pw-cli at PTP start)."
    log_error "The file(s) above come from the network-audio fork's install.sh"
    log_error "--pipewire/ALSA setup and would duplicate/conflict with the GUI setup."
    log_error "Remove them manually, then restart PipeWire:"
    log_error "  rm -f \"$ACTUAL_HOME/.config/pipewire/pipewire.conf.d/50-inferno.conf\""
    log_error "  sudo rm -f /etc/alsa/conf.d/50-inferno.conf"
    log_error "  rm -f \"$ACTUAL_HOME/.config/systemd/user/pipewire.service.d/inferno-clock.conf\""
    log_error "  systemctl --user daemon-reload"
    log_error "  systemctl --user restart pipewire"
    log_error "Nothing was changed by this installer."
    exit 1
}

main() {
    clear
    cat << 'EOF'
╔══════════════════════════════════════════════════════════════════════════════╗
║                    Inferno Installation Script                              ║
║         Dante Virtual Soundcard Alternative for Linux                       ║
╚═════════════════════════════════════════════════════════════════════════════╝

This script will install and configure:
  • PipeWire (>= 1.4.11) - Audio server
  • statime           - PTP/IEEE 1588 daemon (Rust)
  • inferno           - ALSA plugin for Dante audio
  • Optional: netaudio, Cable, Millisecond

Root privileges are required for system package installation and configuration.
EOF

    if [ "$EUID" -ne 0 ] && [ "$TEST_MODE" = false ]; then
        log_error "This script must be run as root (use sudo)"
        exit 1
    fi

    # Main menu — displayed exactly once by prompt_select (the old
    # hardcoded pre-echo duplicated the list and dropped the fifth
    # option from it).
    echo
    local mode
    mode=$(prompt_select "Select installation mode:" \
        "Full installation (Inferno + Optional tools)" \
        "Inferno only (skip optional tools)" \
        "Optional tools only (skip Inferno - requires existing inferno setup)" \
        "Custom selection" \
        "Cleanup only")
    
    local install_inferno=false
    local install_optional=false
    local install_netaudio=false
    local install_cable=false
    local install_millisecond=false
    local install_gui=false
    local install_cleanup=false

    case "$mode" in
        "Full installation (Inferno + Optional tools)")
            install_inferno=true
            install_optional=true
            install_netaudio=true
            install_cable=true
            install_millisecond=true
            install_gui=true
            install_cleanup=true
            ;;
        "Inferno only (skip optional tools)")
            install_inferno=true
            ;;
        "Optional tools only (skip Inferno - requires existing inferno setup)")
            install_optional=true
            install_netaudio=true
            install_cable=true
            install_millisecond=true
            install_gui=true
            ;;
        "Custom selection")
            # The component decisions are made HERE and only here —
            # the step functions run purely on these flags and never
            # re-ask (prompt dedupe; field report: asked twice).
            install_inferno=$(prompt_yes_no "Install Inferno (statime, inferno plugin, PipeWire config)?" "y" && echo "true" || echo "false")
            install_netaudio=$(prompt_yes_no "Install netaudio (Dante controller)?" "y" && echo "true" || echo "false")
            install_cable=$(prompt_yes_no "Install Cable (PipeWire GUI)?" "y" && echo "true" || echo "false")
            install_millisecond=$(prompt_yes_no "Install Millisecond (realtime tuning)?" "y" && echo "true" || echo "false")
            install_gui=$(prompt_yes_no "Install Inferno GUI (PyQt6 control panel)?" "y" && echo "true" || echo "false")
            install_cleanup=$(prompt_yes_no "Perform PipeWire source and distro cleanup?" "n" && echo "true" || echo "false")
            if [ "$install_netaudio" = "true" ] || [ "$install_cable" = "true" ] || [ "$install_millisecond" = "true" ] || [ "$install_gui" = "true" ]; then
                install_optional=true
            fi
            ;;
        "Cleanup only")
            install_cleanup=true
            ;;
    esac

    if [ "$install_inferno" = "false" ] && [ "$install_optional" = "false" ] && [ "$install_cleanup" = "false" ]; then
        log_info "Nothing selected. Exiting."
        exit 0
    fi

    # Standalone path: only cleanup selected (no inferno, no optional tools)
    if [ "$install_cleanup" = "true" ] && [ "$install_inferno" = "false" ]; then
        step_pipewire_cleanup
        if [ "$install_optional" = "false" ]; then
            log_success "Cleanup complete."
            return 0
        fi
    fi

    # Step 1-11: Inferno core installation
    if [ "$install_inferno" = "true" ]; then
        # Preflight: abort before any system changes if the network-audio
        # fork's own PipeWire/ALSA setup is still present.
        preflight_check_fork_conflicts

        # Step 1: System Update
        step_system_update

        # Step 2: PipeWire Check/Install
        # (Cleanup runs when the installed version is too old, or when it
        # already meets the floor and the user opts into the rebuild)
        step_pipewire

        # Step 4: Required Packages
        step_required_packages

        # Step 4: Rust Toolchain
        step_rust

        # Step 5: Build statime and inferno
        step_build_statime_inferno

        # Step 6: Network Interface Selection
        step_network_interface

        # Step 7: Configure statime
        step_configure_statime

        # Step 8: Build inferno ALSA plugin
        step_build_inferno_plugin

        # Step 9: Install ALSA plugin
        step_install_alsa_plugin

        # Step 10: Configure ALSA (.asoundrc)
        step_configure_alsa

        # Step 11: Configure PipeWire for inferno
        step_configure_pipewire
    fi

    # Step 12-14: Optional tools
    if [ "$install_optional" = "true" ]; then
        if [ "$install_netaudio" = "true" ]; then
            step_optional_netaudio
        fi
        if [ "$install_cable" = "true" ]; then
            step_optional_cable
        fi
        if [ "$install_millisecond" = "true" ]; then
            step_optional_millisecond
        fi
    fi

    # Step 15: Optional - Inferno GUI
    # The GUI decision was made up front (mode menu or custom y/n) —
    # the step runs only when selected and never re-asks.
    if [ "$install_gui" = "true" ]; then
        step_optional_gui
    fi
    log_success "Installation complete!"
    show_summary
}

# =============================================================================
# STEP FUNCTIONS
# =============================================================================

step_system_update() {
    log_step "Step 1: System Update"
    run_cmd_sudo "apt-get update"
    if prompt_yes_no "Upgrade all packages? (recommended)" "y"; then
        run_cmd_sudo "apt-get upgrade -y"
    fi
    log_success "System update complete"
}

step_pipewire() {
    log_step "Step 2: PipeWire Version Check"
    
    local pw_version
    if [ "$TEST_MODE" = true ]; then
        # In test mode, simulate an older version to test the build flow
        pw_version="0.3"
        log_info "[TEST MODE] Simulating PipeWire version: $pw_version"
    else
        # Version from "pipewire --version": prefer the library linked at
        # runtime ("Linked with libpipewire X.Y.Z"), else the last match.
        local ver_out
        ver_out=$(pipewire --version 2>/dev/null || true)
        pw_version=$(printf '%s\n' "$ver_out" | grep -i 'linked' | grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?' | head -1 || true)
        if [ -z "$pw_version" ]; then
            pw_version=$(printf '%s\n' "$ver_out" | grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?' | tail -1 || true)
        fi
    fi
    
    if [ -z "$pw_version" ]; then
        log_warn "PipeWire not found"
        pw_version="0.0"
    fi
    
    log_info "Detected PipeWire version: $pw_version"
    
    # Compare version with 1.4.11
    local major minor patch
    major=$(echo "$pw_version" | cut -d. -f1)
    minor=$(echo "$pw_version" | cut -d. -f2)
    patch=$(echo "$pw_version" | cut -d. -f3)
    
    # Default patch to 0 if not present
    [ -z "$patch" ] && patch=0
    
    # Check if version >= 1.4.11
    local version_ok=false
    if [ "$major" -gt 1 ]; then
        version_ok=true
    elif [ "$major" -eq 1 ]; then
        if [ "$minor" -gt 4 ]; then
            version_ok=true
        elif [ "$minor" -eq 4 ]; then
            if [ "$patch" -ge 11 ]; then
                version_ok=true
            fi
        fi
    fi
    
    if [ "$version_ok" = true ]; then
        log_success "PipeWire >= 1.4.11 is already installed ($pw_version)"
        if ! prompt_yes_no "Build and install the latest PipeWire version anyway?" "n"; then
            log_info "Installed version $pw_version is kept."
            return 0
        fi
        log_info "Rebuild selected - continuing with cleanup (if enabled) and build."
    else
        log_warn "PipeWire version is older than 1.4.11 (current: $pw_version)"
        log_info "Building PipeWire from source requires development packages and takes several minutes."
        if ! prompt_yes_no "Build and install latest PipeWire from source?" "y"; then
            log_info "Skipping PipeWire build. Note: inferno may not work correctly with PipeWire < 1.4.11"
            return 0
        fi
    fi
    
    # Clean up old PipeWire leftovers BEFORE rebuilding.
    # Order: version check -> cleanup -> build/installation. Cleanup runs when
    # the installed version is too old, or when it already meets the floor and
    # the user opted into the rebuild (only if cleanup is enabled).
    if [ "${install_cleanup:-false}" = "true" ]; then
        if ! step_pipewire_cleanup; then
            log_error "PipeWire cleanup aborted. Installation will be terminated."
            exit 1
        fi
    fi

    log_step "Installing PipeWire build dependencies"
    run_cmd_sudo "apt-get install -y \
        meson ninja-build pkg-config git \
        build-essential \
        libsystemd-dev libudev-dev libasound2-dev \
        libbluetooth-dev libavahi-client-dev \
        libfftw3-dev liblcms2-dev libvulkan-dev \
        libsbc-dev libssl-dev libdbus-1-dev \
        libreadline-dev libsndfile1-dev \
        liblilv-dev libserd-dev libsord-dev \
        libzstd-dev libb2-dev \
        libglib2.0-dev libpulse-dev \
        libjack-jackd2-dev \
        libgstreamer1.0-dev libgstreamer-plugins-base1.0-dev \
        libcamera-dev libdrm-dev libva-dev \
        bluez \
        libfreeaptx-dev liblc3-dev libldacbt-{abr,enc}-dev \
        libpipewire-0.3-dev \
        libldacbt-abr-dev libldacbt-enc-dev \
        libopenaptx-dev libmysofa-dev"

    log_step "Cloning and building PipeWire (meson/ninja)"
    if [ "$TEST_MODE" = false ] && [ -d "$ACTUAL_HOME/pipewire" ]; then
        log_info "Removing existing pipewire directory..."
        run_cmd_sudo "rm -rf \"$ACTUAL_HOME/pipewire\""
    fi
    run_as_user "cd \"$ACTUAL_HOME\" && git clone https://gitlab.freedesktop.org/pipewire/pipewire.git"
    run_as_user "cd \"$ACTUAL_HOME/pipewire\" && meson setup build --prefix=/usr/local -Ddocs=disabled -Dman=disabled -Dsystemd-user-service=enabled -Dlibsystemd=enabled -Dudev=enabled -Dbluez5=enabled -Dvulkan=disabled -Dgstreamer=disabled -Dlibcamera=disabled -Djack=enabled -Dlibpulse=enabled -Dalsa=enabled -Dsession-managers=wireplumber -Dlibffado=disabled -Droc=disabled -Dlv2=enabled -Dv4l2=enabled -Dbluez5-codec-aptx=enabled -Dbluez5-codec-lc3=enabled -Dbluez5-codec-ldac=enabled -Dlibmysofa=enabled"
    run_as_user "cd \"$ACTUAL_HOME/pipewire\" && ninja -C build"
    run_cmd_sudo "cd \"$ACTUAL_HOME/pipewire\" && ninja -C build install"

    # Write manifest of installed source files for safe cleanup later.
    # Only create if this installer created the installation (prefix = /usr/local).
    if [ "$TEST_MODE" = false ]; then
        MANIFEST_DIR="$ACTUAL_HOME/.pipewire"
        MANIFEST_FILE="$MANIFEST_DIR/manifest.txt"
        # Only create manifest if installed under /usr/local (our standard prefix)
        if echo "/usr/local" | grep -q "/usr/local"; then
            log_step "Writing PipeWire source manifest for future cleanup"
            # A previous run's manifest is root-owned 0600; a user-side
            # redirect cannot truncate it. Remove it as root first.
            run_cmd_sudo "rm -f \"$MANIFEST_FILE\""
            run_as_user "mkdir -p \"$MANIFEST_DIR\""
            # Find all files installed under /usr/local that belong to this build
            run_as_user "find /usr/local -type f -not -path '*/lib/python*' -not -path '*/share/doc/*' -not -path '*/man/*' 2>/dev/null | sort > \"$MANIFEST_FILE\""
            run_as_user "find /usr/local -type l -not -path '*/lib/python*' -not -path '*/share/doc/*' -not -path '*/man/*' 2>/dev/null | sort >> \"$MANIFEST_FILE\""
            # Make manifest root-owned so cleanup can verify
            run_cmd_sudo "chown root:root \"$MANIFEST_FILE\""
            run_cmd_sudo "chmod 0600 \"$MANIFEST_FILE\""
            log_info "Manifest written to $MANIFEST_FILE"
        fi
    fi

    run_cmd_sudo "ldconfig"
    
    log_step "Restarting PipeWire services (as user)"
    run_as_user_interactive 'echo "⚠️  Please close ALL audio apps (Browser, VLC, qpwgraph, DAWs, ...)" && read -rp "Press Enter when done..."'
    run_as_user "systemctl --user daemon-reload"
    run_as_user "systemctl --user restart pipewire pipewire-pulse wireplumber"

    log_step "Cleaning up old WirePlumber Lua configs"
    run_as_user 'if [ -d "$HOME/.config/wireplumber/main.lua.d" ]; then mv "$HOME/.config/wireplumber/main.lua.d" "$HOME/.config/wireplumber/main.lua.d.bak.$(date +%s)" && echo "Old WirePlumber Lua configs moved to .bak"; fi'

    log_step "Enabling PipeWire user services"
    run_as_user "systemctl --user daemon-reload"
    run_as_user "systemctl --user enable --now pipewire pipewire-pulse wireplumber"

    log_step "Verifying installation"
    run_as_user "$(declare -f verify_installation); verify_installation"

    echo ""
    echo "✅ Done. PipeWire $(pipewire --version) is running."
    echo "   Check: pw-cli info all | head -20"
    echo "   Jack: pw-jack <your-app>"
}

step_pipewire_cleanup() {
    log_step "PipeWire Cleanup"

    # -------------------------------------------------------------------------
    # 1. Detect distro packages of the PipeWire families (dpkg-query)
    # -------------------------------------------------------------------------
    log_info "Detected distro packages (dpkg-query):"
    local -a PKGS=()
    mapfile -t PKGS < <(
        dpkg-query -W -f='${binary:Package}\t${db:Status-Status}\n' 2>/dev/null |
        awk -F '\t' '$2 == "installed" && ($1 ~ /^pipewire($|-)/ || $1 ~ /^libpipewire-/ || $1 ~ /^libspa-/ || $1 ~ /^wireplumber($|-)/ || $1 ~ /^libwireplumber-/ || $1 == "gstreamer1.0-pipewire") { print $1 }' | sort -u
    )
    if ((${#PKGS[@]})); then
        printf '  %s\n' "${PKGS[@]}"
    else
        log_info "No matching installed packages found."
    fi

    # -------------------------------------------------------------------------
    # 2. Back up configurations (before any change)
    # -------------------------------------------------------------------------
    local timestamp backup_dir
    timestamp=$(date +%Y%m%d-%H%M%S)
    backup_dir="/var/backups/pipewire-cleanup-$timestamp"
    local -a backup_paths=()
    local p
    for p in \
        /etc/pipewire /etc/wireplumber \
        /etc/alsa/conf.d/50-pipewire.conf \
        /etc/alsa/conf.d/99-pipewire-default.conf \
        /etc/security/limits.d/25-pw-rlimits.conf \
        "$ACTUAL_HOME/.config/pipewire" "$ACTUAL_HOME/.config/wireplumber" \
        "$ACTUAL_HOME/.config/systemd/user/pipewire.service.d" \
        "$ACTUAL_HOME/.config/systemd/user/pipewire-pulse.service.d" \
        "$ACTUAL_HOME/.config/systemd/user/wireplumber.service.d"
    do
        if [[ -e "$p" || -L "$p" ]]; then
            backup_paths+=("$p")
        fi
    done

    if ((${#backup_paths[@]})); then
        log_info "Configuration backup to $backup_dir"
        local tar_args=""
        printf -v tar_args '%q ' "${backup_paths[@]}"
        run_cmd_sudo "mkdir -p -m 0700 \"$backup_dir\""
        run_cmd_sudo "tar -czpf \"$backup_dir/configuration.tar.gz\" --absolute-names $tar_args"
        run_cmd_sudo "chmod 0600 \"$backup_dir/configuration.tar.gz\""
    else
        log_info "No known configuration directories/files to back up found."
    fi

    # -------------------------------------------------------------------------
    # 3. Simulate APT purge, check the safety gate, explicit confirmation
    # -------------------------------------------------------------------------
    local purge_allowed=false
    if ((${#PKGS[@]})); then
        log_info "APT purge simulation (please review the list of packages to be removed):"
        local sim_out=""
        local sim_rc=0
        sim_out=$(LC_ALL=C apt-get -s purge --no-auto-remove "${PKGS[@]}" 2>&1) || sim_rc=$?
        printf '%s\n' "$sim_out"
        if ((sim_rc == 0)); then
            local gate_prog='$0 == "The following packages will be REMOVED:" { s = "R"; next }
$0 == "The following NEW packages will be installed:" { s = "N"; next }
/^[^ ]/ { s = ""; next }
s == "R" || s == "N" {
  line = $0
  gsub(/\*/, "", line)
  gsub(/,/, " ", line)
  n = split(line, a, /[ \t]+/)
  for (i = 1; i <= n; i++) {
    pkg = a[i]
    if (pkg == "") continue
    ok = (pkg ~ /^pipewire($|-)/ || pkg ~ /^libpipewire-/ || pkg ~ /^libspa-/ || pkg ~ /^wireplumber($|-)/ || pkg ~ /^libwireplumber-/ || pkg == "gstreamer1.0-pipewire")
    if (s == "N" || !ok) print pkg
  }
  }'
            local violations=""
            violations=$(printf '%s\n' "$sim_out" | awk "$gate_prog" | sort -u) \
                || violations="Evaluation failed"
            # Fail-safe: no exact REMOVED header in the C-locale output
            # (apt reworded the section) -> evaluation unreliable,
            # violations stays locked and the purge is skipped.
            if ! grep -qxF 'The following packages will be REMOVED:' <<<"$sim_out"; then
                violations="Evaluation failed"
            fi
            if [ -n "$violations" ]; then
                log_warn "Purge skipped (safety gate): affected packages outside the PipeWire families, or evaluation failed:"
                printf '%s\n' "$violations" | sed 's/^/    /'
                log_warn "Distro packages stay installed (desktop/DE depends on these packages)."
                log_info "The source build to /usr/local takes precedence (PATH/ld.so.cache/systemd)."
            else
                purge_allowed=true
            fi
        else
            log_warn "APT simulation failed - nothing will be removed."
        fi

        if [ "$purge_allowed" = "true" ] && [ "$TEST_MODE" = false ]; then
            printf '\nAPT will remove the packages/dependencies shown above.\n'
            printf 'If desktop, audio, Bluetooth or other required packages are affected: ABORT.\n'
            local answer=""
            read -r -p "Enter PURGE exactly to continue: " answer || answer=""
            if [ "$answer" != "PURGE" ]; then
                log_error "Aborted by the user - no packages have been removed yet (backup only was created)."
                return 1
            fi
            # Stop the user's audio services before packages are removed
            local unit
            for unit in pipewire.service pipewire.socket \
                        pipewire-pulse.service pipewire-pulse.socket \
                        wireplumber.service pipewire-media-session.service; do
                run_as_user "systemctl --user stop \"$unit\" >/dev/null 2>&1 || true"
            done
        fi
    else
        log_info "APT purge skipped: no matching packages installed."
    fi

    # -------------------------------------------------------------------------
    # 4. Remove only exact files from the root-owned manifest
    #    (never automatic uninstall via the build tool)
    # -------------------------------------------------------------------------
    local MANIFEST="$ACTUAL_HOME/.pipewire/manifest.txt"
    if [[ -e "$MANIFEST" ]]; then
        local owner
        owner=$(stat -c '%u' "$MANIFEST" 2>/dev/null || printf 'unknown')
        if [ "$owner" != "0" ]; then
            log_error "Manifest is not root-owned (owner: $owner): $MANIFEST - aborting."
            return 1
        fi
        log_info "Checking source installation manifest: $MANIFEST"

        local path
        while IFS= read -r path || [[ -n "$path" ]]; do
            [[ -z "$path" || "$path" == \#* ]] && continue
            if [[ "$path" != /* ]]; then
                log_warn "Relative manifest path skipped: $path"
                continue
            fi
            if [[ "$path" == "/" ]]; then
                log_warn "Root path in the manifest skipped."
                continue
            fi
            case "$path" in
                /usr/*|/opt/*) ;;
                *)
                    log_warn "Path outside allowed prefixes skipped: $path"
                    continue
                    ;;
            esac
            # Directories are never removed via the manifest.
            if [[ -d "$path" && ! -L "$path" ]]; then
                log_warn "Directory will not be removed: $path"
                continue
            fi
            if ! [[ -e "$path" || -L "$path" ]]; then
                continue
            fi
            # Files managed by dpkg are left to APT.
            if dpkg-query -S "$path" >/dev/null 2>&1; then
                log_warn "Managed by dpkg, kept: $path"
                continue
            fi
            log_info "Removing source file: $path"
            run_cmd_sudo "rm -f -- \"$path\""
        done < "$MANIFEST"

        log_info "Manifest file kept for traceability: $MANIFEST"
    else
        log_warn "No installation manifest created by this installer found: $MANIFEST"
        log_warn "Unknown/earlier source installations will NOT be deleted automatically."
        log_warn "For old installations, first determine the build directory/prefix and inventory the files."
    fi

    # -------------------------------------------------------------------------
    # 5. Remove distro packages via APT (after manifest handling)
    # -------------------------------------------------------------------------
    if [ "$purge_allowed" = "true" ]; then
        log_info "Removing distro packages via APT..."
        run_cmd_sudo "apt-get purge --no-auto-remove -y ${PKGS[*]}"
    elif ((${#PKGS[@]})); then
        log_info "APT purge skipped (safety gate: cascade outside the PipeWire families or simulation failed)."
    else
        log_info "No distro packages to remove."
    fi

    # -------------------------------------------------------------------------
    # 6. Configurations are kept (default behavior)
    # -------------------------------------------------------------------------
    log_info "Configurations are kept (backup: $backup_dir, if created)."

    # -------------------------------------------------------------------------
    # 7. Final check: remaining files and services
    # -------------------------------------------------------------------------
    log_info "Final check:"
    local cmd
    for cmd in pipewire pipewire-pulse wireplumber wpctl; do
        if command -v "$cmd" >/dev/null 2>&1; then
            log_info "  Still in PATH: $cmd -> $(command -v "$cmd")"
        else
            log_info "  Not in PATH: $cmd"
        fi
    done

    local prefix count
    for prefix in /usr/local /usr /opt; do
        count=$(find "$prefix" -name 'pipewire*' -type f 2>/dev/null | wc -l || true)
        if (( count > 0 )); then
            log_info "  $count PipeWire files remaining under $prefix"
        fi
    done

    run_cmd_sudo "ldconfig"
    run_as_user "systemctl --user daemon-reload >/dev/null 2>&1 || true"
    log_success "Cleanup complete."
    log_info "Review the final check above before the new installation starts."
    return 0
}

verify_installation() {
    echo "=== Installation Verification ==="

    pipewire --version | head -1
    wireplumber --version | head -1

    echo -e "\nBinaries:"
    which pipewire wireplumber pw-cli pw-jack | sed 's/^/  /'

    echo -e "\nServices:"
    systemctl --user is-active pipewire pipewire-pulse wireplumber | sed 's/^/  /'

    echo -e "\n✅ PipeWire $(pipewire --version | awk '{print $3}') + WirePlumber $(wireplumber --version | awk '{print $3}') ready"
}

step_required_packages() {
    log_step "Step 3: Installing Required System Packages"
    run_cmd_sudo "apt-get install -y git build-essential libasound2-dev pkg-config qpwgraph curl ca-certificates alsa-utils"
    log_success "Required packages installed"
}

step_rust() {
    log_step "Step 4: Installing Rust Toolchain"
    
    if command -v cargo &> /dev/null; then
        log_info "Rust is already installed: $(cargo --version)"
        if ! prompt_yes_no "Reinstall/update Rust toolchain?" "n"; then
            return 0
        fi
    fi
    
    log_info "Installing rustup..."
    run_cmd "curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y"
    run_cmd "source \"\$HOME/.cargo/env\""
    
    # Add to current shell
    export PATH="$HOME/.cargo/bin:$PATH"
    
    if [ "$TEST_MODE" = true ]; then
        log_success "Rust installed: cargo 1.80.0 (simulated)"
    else
        log_success "Rust installed: $(cargo --version)"
    fi
}

step_build_statime_inferno() {
    log_step "Step 5: Downloading and Building statime & inferno"
    
    run_cmd "mkdir -p \"$WORK_DIR\""
    run_cmd "cd \"$WORK_DIR\""
    
    log_info "Cloning statime (inferno-dev branch)..."
    # Remove existing directory to allow clean clone
    if [ "$TEST_MODE" = false ] && [ -d "$STATIME_DIR" ]; then
        log_info "Removing existing statime directory..."
        rm -rf "$STATIME_DIR"
    fi
    run_cmd "git clone --recurse-submodules -b inferno-dev https://github.com/teodly/statime \"$STATIME_DIR\""
    
    log_info "Cloning inferno (network-audio fork, dev branch)..."
    if [ "$TEST_MODE" = false ] && [ -d "$INFERNO_DIR" ]; then
        log_info "Removing existing inferno directory..."
        rm -rf "$INFERNO_DIR"
    fi
    run_cmd "git clone --recursive -b dev https://github.com/network-audio/inferno \"$INFERNO_DIR\""
    
    log_step "Building statime..."
    run_cmd "cd \"$STATIME_DIR\" && cargo build"
    
    if [ "$TEST_MODE" = true ] || [ -f "$STATIME_DIR/target/debug/statime" ]; then
        log_success "statime built successfully"
        if [ "$TEST_MODE" = false ]; then
            ls -lh "$STATIME_DIR/target/debug/statime"
        else
            echo "[TEST MODE] Simulated binary at $STATIME_DIR/target/debug/statime"
        fi
    else
        log_error "statime build failed - binary not found"
        exit 1
    fi

    # Hand the cloned and built tree back to the invoking user
    # (this script runs as root under sudo).
    if [ "$TEST_MODE" = false ] && [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
        log_info "Fixing ownership of $WORK_DIR (user $SUDO_USER_VAL)..."
        chown -R "$SUDO_USER_VAL:$SUDO_USER_VAL" "$WORK_DIR" 2>/dev/null || true
    fi
}

step_network_interface() {
    log_step "Step 6: Network Interface Selection"
    
    log_info "Available network interfaces:"
    if [ "$TEST_MODE" = true ]; then
        # Simulate interfaces in test mode
        echo "  eth0  UP  192.168.1.100/24"
        echo "  enp3s0  UP  10.0.0.50/24"
        interfaces=("eth0" "enp3s0")
    else
        ip -br addr | grep -v "lo " | while read -r line; do
            echo "  $line"
        done
        
        # Get list of interfaces (excluding loopback)
        local interfaces=()
        while IFS= read -r line; do
            iface=$(echo "$line" | awk '{print $1}')
            [ -n "$iface" ] && interfaces+=("$iface")
        done < <(ip -br link | grep -v "lo " | awk '{print $1}')
        
        if [ ${#interfaces[@]} -eq 0 ]; then
            log_error "No network interfaces found (excluding loopback)"
            exit 1
        fi
    fi
    
    echo
    log_info "Note: This can be changed later in the statime config files or by re-running the script."
    SELECTED_IFACE=$(prompt_select "Select the network interface for Dante/PTP:" "${interfaces[@]}")
    log_success "Selected interface: $SELECTED_IFACE"
    
    # Get IP address for selected interface
    SELECTED_IP=$(ip -br addr show "$SELECTED_IFACE" 2>/dev/null | awk '{print $3}' | cut -d/ -f1 | head -1) || true
    log_info "IP address for $SELECTED_IFACE: ${SELECTED_IP:-"(not assigned)"}"
    
    # Save for later steps
    if [ "$TEST_MODE" = true ]; then
        mkdir -p "$WORK_DIR"
    fi
    echo "$SELECTED_IFACE" > "$WORK_DIR/selected_interface.txt"
    echo "$SELECTED_IP" > "$WORK_DIR/selected_ip.txt"
}

# Create default statime config file if missing
create_statime_config() {
    local config_file="$1"
    local ptp_version="$2"
    
    if [[ "$ptp_version" == "v1" ]]; then
        cat > "$config_file" << 'TOMLEOF'
# statime PTPv1 configuration for Inferno
# IEEE 1588-2002

[global]
domain = 0
interface = "eth0"
log_level = "trace"

[port]
sync_interval = 0
announce_interval = 1
announce_receipt_timeout = 3
delay_mechanism = "E2E"
TOMLEOF
    else
        cat > "$config_file" << 'TOMLEOF'
# statime PTPv2 configuration for Inferno
# IEEE 1588-2008

[global]
domain = 0
interface = "eth0"
log_level = "trace"
two_step_flag = true

[port]
sync_interval = 0
announce_interval = 1
announce_receipt_timeout = 3
delay_mechanism = "E2E"
TOMLEOF
    fi
    log_success "Created default $config_file"
}

step_configure_statime() {
    log_step "Step 7: Configuring statime (PTP)"
    
    local iface
    iface=$(cat "$WORK_DIR/selected_interface.txt")
    
    # PTP version selection - no default recommendation
    local ptp_version
    log_info "Note: This can be changed later by re-running the script or editing the statime config files."
    ptp_version=$(prompt_select "Select PTP version for clock synchronization:" "PTPv1 (IEEE 1588-2002)" "PTPv2 (IEEE 1588-2008)")
    
    if [[ "$ptp_version" == "PTPv1"* ]]; then
        CONFIG_FILE="inferno-ptpv1.toml"
        PTP_VERSION_FLAG="v1"
    else
        CONFIG_FILE="inferno-ptpv2.toml"
        PTP_VERSION_FLAG="v2"
    fi
    
    log_info "Configuring $CONFIG_FILE for interface $iface..."
    
    run_cmd "cd \"$STATIME_DIR\""
    
    # Ensure config file exists (create from template if needed)
    if [ "$TEST_MODE" = false ] && [ ! -f "$CONFIG_FILE" ]; then
        log_info "Config file $CONFIG_FILE not found, creating default..."
        create_statime_config "$CONFIG_FILE" "$PTP_VERSION_FLAG"
    fi
    
    # Update interface in config file
    if [ "$TEST_MODE" = true ]; then
        echo -e "${YELLOW}[DRY-RUN]${NC} Would update interface in $CONFIG_FILE to $iface"
    else
        # Use sed to replace interface line
        if grep -q "^interface" "$CONFIG_FILE"; then
            sed -i "s/^interface = .*/interface = \"$iface\"/" "$CONFIG_FILE"
        else
            # Add interface if not present (after first line or in appropriate section)
            sed -i "2i interface = \"$iface\"" "$CONFIG_FILE"
        fi
        log_success "Updated $CONFIG_FILE with interface: $iface"
    fi
    
    # Create start script
    local start_script="$WORK_DIR/start-statime.sh"
    cat > "$start_script" << EOF
#!/bin/bash
# Auto-generated statime start script
cd "$STATIME_DIR"
sudo ./target/debug/statime -c "$STATIME_DIR/$CONFIG_FILE"
EOF
    chmod +x "$start_script"
    log_success "Created start script: $start_script"
    
    # Save PTP version choice
    echo "$PTP_VERSION_FLAG" > "$WORK_DIR/ptp_version.txt"
    echo "$CONFIG_FILE" > "$WORK_DIR/statime_config.txt"
}

step_build_inferno_plugin() {
    log_step "Step 8: Building inferno ALSA Plugin"
    
    run_cmd "cd \"$INFERNO_DIR\" && cargo build --release -p alsa_pcm_inferno"
    
    local plugin_path="$INFERNO_DIR/target/release/libasound_module_pcm_inferno.so"
    if [ "$TEST_MODE" = true ] || [ -f "$plugin_path" ]; then
        log_success "inferno ALSA plugin built successfully"
        if [ "$TEST_MODE" = false ]; then
            ls -lh "$plugin_path"
        else
            echo "[TEST MODE] Simulated binary at $plugin_path"
        fi
    else
        log_error "inferno plugin build failed - binary not found at $plugin_path"
        exit 1
    fi

    # The plugin build also writes into $INFERNO_DIR as root; hand the
    # work tree back to the invoking user.
    if [ "$TEST_MODE" = false ] && [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
        log_info "Fixing ownership of $WORK_DIR (user $SUDO_USER_VAL)..."
        chown -R "$SUDO_USER_VAL:$SUDO_USER_VAL" "$WORK_DIR" 2>/dev/null || true
    fi
}

step_install_alsa_plugin() {
    log_step "Step 9: Installing ALSA Plugin"
    
    local plugin_src="$INFERNO_DIR/target/release/libasound_module_pcm_inferno.so"
    local plugin_dst="$ALSA_PLUGIN_DIR/libasound_module_pcm_inferno.so"
    
    # Check ALSA plugin directory
    if [ "$TEST_MODE" = false ] && [ ! -d "$ALSA_PLUGIN_DIR" ]; then
        log_warn "ALSA plugin directory not found: $ALSA_PLUGIN_DIR"
        log_info "Trying alternative locations..."
        # Try to find the correct directory
        local alt_dirs=(
            "/usr/lib/alsa-lib"
            "/usr/lib64/alsa-lib"
            "/usr/local/lib/alsa-lib"
        )
        for d in "${alt_dirs[@]}"; do
            if [ -d "$d" ]; then
                ALSA_PLUGIN_DIR="$d"
                plugin_dst="$ALSA_PLUGIN_DIR/libasound_module_pcm_inferno.so"
                log_info "Found ALSA plugin directory: $ALSA_PLUGIN_DIR"
                break
            fi
        done
    elif [ "$TEST_MODE" = true ]; then
        log_info "[TEST MODE] Using default ALSA plugin directory: $ALSA_PLUGIN_DIR"
    fi
    
    # Remove any existing inferno plugin (symlink or regular file) before installing new one
    if [ "$TEST_MODE" = false ]; then
        if [ -L "$plugin_dst" ] || [ -f "$plugin_dst" ]; then
            log_info "Removing existing inferno ALSA plugin at $plugin_dst"
            run_cmd_sudo "rm -f \"$plugin_dst\""
        fi
    else
        log_info "[TEST MODE] Would remove existing ALSA plugin at $plugin_dst"
    fi
    
    run_cmd_sudo "ln -sf \"$plugin_src\" \"$plugin_dst\""
    
    if [ "$TEST_MODE" = false ]; then
        if [ -L "$plugin_dst" ] && [ -e "$plugin_dst" ]; then
            log_success "ALSA plugin installed at $plugin_dst"
            ls -l "$plugin_dst"
        else
            log_error "Failed to create symlink for ALSA plugin"
            exit 1
        fi
    else
        log_success "[DRY-RUN] Would install ALSA plugin to $plugin_dst"
    fi
    
    # Test plugin listing
    log_info "Testing ALSA plugin detection..."
    if [ "$TEST_MODE" = true ]; then
        run_cmd "aplay -L | grep -i inferno"
    else
        # grep returns 1 if no matches, don't fail script
        run_cmd "aplay -L | grep -i inferno || true"
    fi
}

step_configure_alsa() {
    log_step "Step 10: Configuring ALSA (.asoundrc)"
    
    local iface
    iface=$(cat "$WORK_DIR/selected_interface.txt")
    local ip_addr
    ip_addr=$(cat "$WORK_DIR/selected_ip.txt" 2>/dev/null || echo "")
    
    echo
    log_info "Configure inferno audio parameters:"
    log_info "Note: These can be changed later by editing ~/.asoundrc"
    
    local sample_rate
    sample_rate=$(prompt_input "Sample rate" "48000")
    
    local tx_channels
    tx_channels=$(prompt_input "TX channels (output to network)" "24")
    
    local rx_channels
    rx_channels=$(prompt_input "RX channels (input from network)" "24")
    
    local bind_ip
    # Auto-detect IP from interface, use as default
    if [ -n "$ip_addr" ]; then
        bind_ip="$ip_addr"
        log_info "Auto-detected bind IP for $iface: $bind_ip"
    else
        log_warn "No IP assigned to $iface, using interface name as bind address"
        bind_ip="$iface"
    fi
    log_info "Note: This can be changed later by editing ~/.asoundrc"
    # Allow override if needed
    if prompt_yes_no "Use detected bind IP ($bind_ip)?" "y"; then
        :  # Keep detected IP
    else
        bind_ip=$(prompt_input "Enter custom bind IP address" "$bind_ip")
    fi
    
    local device_name
    device_name=$(prompt_input "Device name" "Inferno")
    
    log_info "Writing $ASOUNDRC..."
    
    cat > "$ASOUNDRC" << EOF
pcm.inferno {
    type inferno

    NAME "$device_name"
    SAMPLE_RATE "$sample_rate"

    TX_CHANNELS $tx_channels
    RX_CHANNELS $rx_channels

    BIND_IP "$bind_ip"

    hint {
        show on
        description "Inferno Dante Virtual Soundcard"
    }
}
EOF
    
    log_success "Created $ASOUNDRC"
    log_info "You can modify this file later to change audio parameters."

    # Hand the written config back to the invoking user; the work tree
    # also picked up root-owned files since the build steps (interface
    # selection, statime TOML edits, start script).
    if [ "$TEST_MODE" = false ] && [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
        log_info "Fixing ownership of $ASOUNDRC and $WORK_DIR (user $SUDO_USER_VAL)..."
        chown "$SUDO_USER_VAL:$SUDO_USER_VAL" "$ASOUNDRC" 2>/dev/null || true
        chown -R "$SUDO_USER_VAL:$SUDO_USER_VAL" "$WORK_DIR" 2>/dev/null || true
    fi
}

step_configure_pipewire() {
    log_step "Step 11: Configuring PipeWire for inferno"
    
    local override_dir="$ACTUAL_HOME/.config/systemd/user/pipewire.service.d"
    local override_file="$override_dir/override.conf"
    
    run_cmd "mkdir -p \"$override_dir\""
    
    cat > "$override_file" << 'EOF'
[Service]
SystemCallFilter=@clock
EOF
    
    # Fix ownership if running as root
    if [ "$TEST_MODE" = false ] && [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
        chown -R "$SUDO_USER_VAL:$SUDO_USER_VAL" "$ACTUAL_HOME/.config/systemd/user/pipewire.service.d" 2>/dev/null || true
    fi
    
    log_success "Created PipeWire override: $override_file"
    
    if [ "$TEST_MODE" = false ]; then
        log_info "Restarting PipeWire services (as user $SUDO_USER_VAL)..."
        if [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
            # Run systemctl --user as the actual user
            run_cmd_sudo "sudo -u $SUDO_USER_VAL XDG_RUNTIME_DIR=/run/user/$(id -u $SUDO_USER_VAL) systemctl --user restart pipewire"
            run_cmd_sudo "sudo -u $SUDO_USER_VAL XDG_RUNTIME_DIR=/run/user/$(id -u $SUDO_USER_VAL) systemctl --user restart wireplumber"
        else
            run_cmd "systemctl --user restart pipewire"
            run_cmd "systemctl --user restart wireplumber"
        fi
        sleep 2
        if [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
            run_cmd_sudo "sudo -u $SUDO_USER_VAL XDG_RUNTIME_DIR=/run/user/$(id -u $SUDO_USER_VAL) systemctl --user status pipewire --no-pager"
        else
            run_cmd "systemctl --user status pipewire --no-pager"
        fi
    else
        log_info "[DRY-RUN] Would restart PipeWire services"
    fi
    
    log_warn "Note: A reboot or re-login may be required for PipeWire changes to take full effect."
}

step_optional_netaudio() {
    log_step "Step 12: Optional - netaudio (Dante Controller alternative)"

    # The install decision was made in main() (mode menu or custom
    # y/n) — this step never re-asks it. Only secondary decisions
    # (method, systemd service, browser) are prompted here.
    log_info "Fetching latest netaudio release..."
    local latest_version
    latest_version=$(fetch_latest_release "chris-ritsen/network-audio-controller")
    if [ -n "$latest_version" ]; then
        log_info "Latest netaudio version: $latest_version"
    else
        log_warn "Could not fetch latest version, will install latest from PyPI"
    fi
    
    log_info "netaudio installation options:"
    echo "  1) Install via pipx (recommended - isolated environment for CLI tools)"
    echo "  2) Build from source (requires Rust)"
    echo "  3) Skip installation"
    
    local choice
    choice=$(prompt_select "Select installation method:" "pipx install (recommended)" "Build from source" "Skip")
    
    case "$choice" in
        "pipx install (recommended)")
            log_info "Installing netaudio via pipx (isolated environment)..."
            # Ensure pipx is installed
            if ! command -v pipx &> /dev/null; then
                log_info "pipx not found, installing..."
                run_cmd_sudo "apt-get install -y pipx"
            fi
            # Run pipx as actual user to install to correct location (~/.local/bin)
            if [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
                run_cmd_sudo "sudo -H -u $SUDO_USER_VAL bash -c 'pipx ensurepath'"
                run_cmd_sudo "sudo -H -u $SUDO_USER_VAL bash -c 'pipx install --force netaudio'"
            else
                run_cmd "pipx ensurepath"
                run_cmd "pipx install --force netaudio"
            fi
            log_info "netaudio includes CLI, daemon, and web UI"
            ;;
        "Build from source")
            log_info "Building netaudio from source..."
            # Check for Rust/Cargo (required for building)
            if ! command -v cargo &> /dev/null; then
                log_warn "Rust/Cargo not found. Installing Rust toolchain for user $SUDO_USER_VAL..."
                if [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
                    # Run entire pipeline as target user (wrap in bash -c to ensure pipe runs as user)
                    run_cmd_sudo "sudo -H -u $SUDO_USER_VAL bash -c 'curl --proto "=https" --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y'"
                    run_cmd_sudo "sudo -H -u $SUDO_USER_VAL bash -c 'source "$ACTUAL_HOME/.cargo/env" && export PATH="$ACTUAL_HOME/.cargo/bin:\$PATH"'"
                    export PATH="$ACTUAL_HOME/.cargo/bin:$PATH"
                else
                    run_cmd "curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y"
                    run_cmd "source "$ACTUAL_HOME/.cargo/env""
                    export PATH="$ACTUAL_HOME/.cargo/bin:$PATH"
                fi
            fi
            
            # Install build dependencies (JACK, ALSA, PulseAudio development libraries)
            log_info "Installing build dependencies for netaudio (JACK, ALSA, PulseAudio)..."
            run_cmd_sudo "apt-get install -y libjack-jackd2-dev libasound2-dev libpulse-dev libdbus-1-dev pkg-config"
            
            # Fix cargo permissions for the actual user
            if [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
                log_info "Fixing cargo permissions for user $SUDO_USER_VAL..."
                run_cmd_sudo "sudo -H -u $SUDO_USER_VAL bash -c 'mkdir -p "$ACTUAL_HOME/.cargo" && chown -R $SUDO_USER_VAL:$SUDO_USER_VAL "$ACTUAL_HOME/.cargo" 2>/dev/null || true'"
                run_cmd_sudo "sudo -H -u $SUDO_USER_VAL bash -c 'mkdir -p "$ACTUAL_HOME/network-audio-controller" && chown -R $SUDO_USER_VAL:$SUDO_USER_VAL "$ACTUAL_HOME/network-audio-controller" 2>/dev/null || true'"
                # Also fix target directory if it exists (cargo build creates it)
                run_cmd_sudo "sudo -H -u $SUDO_USER_VAL bash -c 'mkdir -p "$ACTUAL_HOME/network-audio-controller/target" && chown -R $SUDO_USER_VAL:$SUDO_USER_VAL "$ACTUAL_HOME/network-audio-controller/target" 2>/dev/null || true'"
            fi
            
            # Remove existing directory if present
            if [ "$TEST_MODE" = false ] && [ -d "$ACTUAL_HOME/network-audio-controller" ]; then
                log_info "Removing existing network-audio-controller directory..."
                rm -rf "$ACTUAL_HOME/network-audio-controller"
            fi
            # Run git clone as actual user to avoid permission issues
            if [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
                run_cmd_sudo "sudo -H -u $SUDO_USER_VAL bash -c 'cd "$ACTUAL_HOME" && git clone https://github.com/chris-ritsen/network-audio-controller.git'"
            else
                run_cmd "cd "$ACTUAL_HOME" && git clone https://github.com/chris-ritsen/network-audio-controller.git"
            fi
            # Build and install with pipx (avoids externally-managed-environment)
            # First ensure pipx is available
            if ! command -v pipx &> /dev/null; then
                log_info "pipx not found, installing..."
                run_cmd_sudo "apt-get install -y pipx"
            fi
            # Run pipx as actual user to install to correct location
            # Include Cargo PATH for building Rust extensions
            if [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
                run_cmd_sudo "sudo -H -u $SUDO_USER_VAL bash -c 'source "$ACTUAL_HOME/.cargo/env" && export PATH="\$ACTUAL_HOME/.cargo/bin:\$PATH" && pipx ensurepath'"
                run_cmd_sudo "sudo -H -u $SUDO_USER_VAL bash -c 'source "$ACTUAL_HOME/.cargo/env" && export PATH="\$ACTUAL_HOME/.cargo/bin:\$PATH" && cd "$ACTUAL_HOME/network-audio-controller" && pipx install --force .'"
            else
                run_cmd "source "$ACTUAL_HOME/.cargo/env" && export PATH="$ACTUAL_HOME/.cargo/bin:\$PATH" && pipx ensurepath"
                run_cmd "cd "$ACTUAL_HOME/network-audio-controller" && pipx install --force ."
            fi
            log_info "Built and installed from source via pipx (isolated environment)"
            ;;
        "Skip")
            log_info "Skipping netaudio installation"
            ;;
    esac
    
    # Daemon setup - only if netaudio was installed
    if [ "$choice" != "Skip" ] && prompt_yes_no "Set up netaudio-daemon as systemd service (auto-start)?" "y"; then
        local service_file="/etc/systemd/system/netaudio-daemon.service"
        local netaudio_daemon_path
        local netaudio_daemon_args=""
        # Find netaudio-daemon binary location (pipx installs to ~/.local/bin)
        if [ -f "$ACTUAL_HOME/.local/bin/netaudio-daemon" ]; then
            netaudio_daemon_path="$ACTUAL_HOME/.local/bin/netaudio-daemon"
        elif [ -f "$ACTUAL_HOME/.local/bin/netaudio" ]; then
            # netaudio might have daemon as subcommand
            netaudio_daemon_path="$ACTUAL_HOME/.local/bin/netaudio"
            netaudio_daemon_args="daemon run"
        elif command -v netaudio-daemon &> /dev/null; then
            netaudio_daemon_path=$(command -v netaudio-daemon)
        else
            netaudio_daemon_path="/usr/local/bin/netaudio-daemon"
        fi
        
        if [ "$TEST_MODE" = true ]; then
            log_info "[TEST MODE] Would create systemd service: $service_file"
            log_info "[TEST MODE] Daemon path: $netaudio_daemon_path"
            log_info "[TEST MODE] Would run: systemctl daemon-reload && systemctl enable netaudio-daemon && systemctl start netaudio-daemon"
        else
            cat > "$service_file" << EOF
[Unit]
Description=netaudio daemon for Dante/AES67 control
After=network.target pipewire.service
Wants=pipewire.service

[Service]
Type=simple
ExecStart=$netaudio_daemon_path $netaudio_daemon_args
Restart=on-failure
User=$SUDO_USER_VAL
Environment=PATH=$ACTUAL_HOME/.local/bin:/usr/local/bin:/usr/bin:/bin

[Install]
WantedBy=multi-user.target
EOF
            run_cmd_sudo "systemctl daemon-reload"
            run_cmd_sudo "systemctl enable netaudio-daemon"
            run_cmd_sudo "systemctl start netaudio-daemon"
            sleep 3
            
            # Show web UI address and offer to open browser
            log_info "Getting netaudio daemon web interface address..."
            local web_url
            local uid
            uid=$(id -u "$SUDO_USER_VAL" 2>/dev/null)
            if [ -n "$uid" ]; then
                web_url=$(sudo -H -u "$SUDO_USER_VAL" bash -c "XDG_RUNTIME_DIR=/run/user/$uid PATH=\"$ACTUAL_HOME/.local/bin:/usr/local/bin:/usr/bin:/bin\" netaudio daemon web 2>/dev/null" | grep -oE 'https?://[^ ]+' | head -1)
            else
                web_url=$(sudo -H -u "$SUDO_USER_VAL" bash -c 'XDG_RUNTIME_DIR=/run/user/$(id -u) PATH="$ACTUAL_HOME/.local/bin:/usr/local/bin:/usr/bin:/bin" netaudio daemon web 2>/dev/null' | grep -oE 'https?://[^ ]+' | head -1)
            fi
            if [ -n "$web_url" ]; then
                log_success "netaudio web UI available at: $web_url"
                if prompt_yes_no "Open netaudio web UI in default browser?" "y"; then
                    log_info "Opening web UI in browser..."
                    sudo -H -u "$SUDO_USER_VAL" bash -c "XDG_RUNTIME_DIR=/run/user/$uid PATH=\"$ACTUAL_HOME/.local/bin:/usr/local/bin:/usr/bin:/bin\" netaudio daemon web --open"
                fi
            else
                log_warn "Could not determine web UI address. Default is usually http://localhost:8777"
                log_info "Try running: netaudio daemon web"
            fi
        fi
        log_success "netaudio-daemon installed and started"
    fi
}

step_optional_cable() {
    log_step "Step 13: Optional - Cable (PipeWire GUI)"
    
    log_info "Fetching latest Cable release..."
    local latest_version
    latest_version=$(fetch_latest_release "magillos/Cable")
    if [ -n "$latest_version" ]; then
        log_info "Latest Cable version: $latest_version"
    else
        log_warn "Could not fetch latest version"
    fi
    
    log_info "Cable is a graphical PipeWire patchbay/routing tool."
    log_info "Recommended installation: Download .deb package from GitHub releases"
    log_info "URL: https://github.com/magillos/Cable/releases"

    # The install decision was made in main() (mode menu or custom
    # y/n) — the .deb download is that decision's effect and is not
    # re-asked here.
    log_info "Fetching latest .deb download URL..."
    local deb_url
    deb_url=$(fetch_latest_asset_url "magillos/Cable" "\.deb$")
    if [ -n "$deb_url" ]; then
        log_info "Downloading: $deb_url"
        run_cmd "cd /tmp && wget -q "$deb_url" -O cable_latest.deb && sudo dpkg -i cable_latest.deb"
        log_success "Cable installed"
    else
        log_warn "Could not find .deb asset. Please download manually from releases page."
    fi
}

step_optional_millisecond() {
    log_step "Step 14: Optional - Millisecond (Realtime Tuning)"
    
    log_info "Millisecond helps tune your system for realtime/low-latency audio."
    log_info "GitHub: https://github.com/gaheldev/Millisecond"

    # The install decision was made in main() (mode menu or custom
    # y/n) — this step never re-asks it. "Run now?" below is a
    # distinct action decision and keeps its own single prompt.
    log_step "Installing Millisecond dependencies"
    run_cmd_sudo "apt-get install -y meson ninja-build build-essential python3-all"
    run_cmd_sudo "apt-get install -y libgtk-4-dev libadwaita-1-dev python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 adwaita-icon-theme"
    
    log_step "Building Millisecond from source"
    # Remove existing directory if present
    if [ "$TEST_MODE" = false ] && [ -d "$ACTUAL_HOME/Millisecond" ]; then
        log_info "Removing existing Millisecond directory..."
        rm -rf "$ACTUAL_HOME/Millisecond"
    fi
    run_cmd "cd "$ACTUAL_HOME" && git clone https://github.com/gaheldev/Millisecond.git"
    run_cmd "cd "$ACTUAL_HOME/Millisecond" && meson setup build/"
    run_cmd_sudo "cd "$ACTUAL_HOME/Millisecond" && meson install -C build/"
    
    if prompt_yes_no "Run Millisecond now to optimize system?" "y"; then
        log_info "Running Millisecond as user $SUDO_USER_VAL..."
        if [ -n "$SUDO_USER_VAL" ] && [ "$SUDO_USER_VAL" != "root" ]; then
            run_cmd_sudo "sudo -H -u $SUDO_USER_VAL bash -c 'millisecond'"
        else
            run_cmd "millisecond"
        fi
    fi
}

step_optional_gui() {
    log_step "Step 15: Optional - Inferno GUI"

    # The install decision was made in main() (mode menu or custom
    # y/n) — this step never re-asks it.

    # Copy GUI source and project files to audio-inferno folder
    local gui_dest="$WORK_DIR/gui"
    # GUI sources come from the installer's own directory (repo
    # checkout). A user who downloaded ONLY this script from a GitHub
    # release has no inferno_gui/ next to it: fall back to a shallow
    # clone of the repository so the GUI step still completes
    # (everything else in this script is cloned from external URLs
    # too). The normal path (script inside a repo checkout) is
    # unchanged: no clone, same copy commands.
    local gui_src
    if [ ! -d "$(dirname "$0")/inferno_gui" ]; then
        log_info "GUI sources not found next to the installer — cloning inferno-gui repository..."
        # Remove a stale clone from an earlier run so the clone is
        # clean (same pattern as the statime/inferno clones in step 5).
        if [ "$TEST_MODE" = false ] && [ -d "$WORK_DIR/inferno-gui-repo" ]; then
            log_info "Removing existing inferno-gui-repo directory..."
            rm -rf "$WORK_DIR/inferno-gui-repo"
        fi
        run_as_user "git clone --depth 1 https://github.com/jayxcfgj/inferno-gui \"$WORK_DIR/inferno-gui-repo\""
        gui_src="$WORK_DIR/inferno-gui-repo"
    else
        gui_src="$(dirname "$0")"
    fi
    if [ -d "$gui_src" ]; then
        gui_src="$(cd "$gui_src" && pwd -P)"
    fi
    # Bake the GUI checkout's branch and commit into the installed package:
    # an installed copy has no .git directory, so build info reads this
    # metadata file instead. safe.directory allows inspecting a checkout
    # owned by the invoking user while the installer runs as root.
    local gui_branch gui_commit
    gui_branch=$(git -c safe.directory="$gui_src" -C "$gui_src" rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)
    gui_commit=$(git -c safe.directory="$gui_src" -C "$gui_src" rev-parse --short HEAD 2>/dev/null || echo unknown)
    log_info "GUI build metadata: branch=$gui_branch, commit=$gui_commit"
    log_info "Copying GUI source and project files to $gui_dest..."
    if [ "$TEST_MODE" = false ]; then
        rm -rf "$gui_dest"
        mkdir -p "$gui_dest"
        # Copy the inferno_gui package
        cp -r "$gui_src/inferno_gui" "$gui_dest/"
        # Copy project files needed for pip install (pyproject.toml, README.md, LICENSE)
        cp "$gui_src/pyproject.toml" "$gui_dest/"
        cp "$gui_src/README.md" "$gui_dest/"
        cp "$gui_src/LICENSE" "$gui_dest/"
        # Write build metadata before chown so the user owns it too.
        python3 - "$gui_dest/inferno_gui/build_metadata.json" "$gui_branch" "$gui_commit" <<'PYEOF'
import json
import sys

path, branch, commit = sys.argv[1:4]
with open(path, "w", encoding="utf-8") as fh:
    json.dump({"branch": branch, "commit": commit}, fh, indent=2)
    fh.write("\n")
PYEOF
        chown -R "$SUDO_USER_VAL:$SUDO_USER_VAL" "$gui_dest" 2>/dev/null || true
    else
        log_info "[TEST MODE] Would copy GUI and project files to $gui_dest"
        log_info "[TEST MODE] Would write build metadata to $gui_dest/inferno_gui/build_metadata.json (branch=$gui_branch, commit=$gui_commit)"
    fi
    
    log_info "Installing Inferno GUI package from $gui_dest..."
    # Install system-wide with pip (requires --break-system-packages on Debian/Ubuntu 24.04+)
    run_cmd_sudo "apt-get install -y python3-tomli python3-pyqt6 python3-pip"
    # Install GUI package system-wide with pip (requires --break-system-packages on Debian/Ubuntu 24.04+)
    run_cmd_sudo "pip install --break-system-packages -e "$WORK_DIR/gui""
    log_success "Inferno GUI installed to $gui_dest"
}

show_summary() {
    log_step "Installation Summary"
    
    echo "Installation Complete!"
    echo ""
    echo "Next Steps:"
    if [ "$install_inferno" = "true" ]; then
        echo "1. Reboot or re-login to ensure all PipeWire changes take effect"
        echo "2. Start statime (PTP daemon): $WORK_DIR/start-statime.sh"
        echo "3. Verify inferno device appears: aplay -L | grep inferno"
        echo "4. In your audio software (DAW, etc.), select "Inferno" as audio device"
    fi
    if [ "$install_netaudio" = "true" ]; then
        echo "5. Use netaudio-web for Dante routing: http://localhost:8080"
    fi
    if [ "$install_cable" = "true" ]; then
        echo "6. Cable (PipeWire GUI) installed - launch from applications menu"
    fi
    if [ "$install_millisecond" = "true" ]; then
        echo "7. Millisecond installed - run 'millisecond' to tune system"
    fi
    echo ""
    if [ "$install_inferno" = "true" ]; then
        echo "Configuration Files:"
        echo "  - statime config: $STATIME_DIR/$(cat "$WORK_DIR/statime_config.txt" 2>/dev/null || echo "inferno-ptpv2.toml")"
        echo "  - ALSA config: $ASOUNDRC"
        echo "  - PipeWire override: $ACTUAL_HOME/.config/systemd/user/pipewire.service.d/override.conf"
        echo "  - Selected interface: $(cat "$WORK_DIR/selected_interface.txt" 2>/dev/null || echo "N/A")"
        echo "  - PTP version: $(cat "$WORK_DIR/ptp_version.txt" 2>/dev/null || echo "v2")"
        echo ""
        echo "Useful Commands:"
        echo "  - Start PTP:     $WORK_DIR/start-statime.sh"
        echo "  - Test ALSA:     aplay -L | grep inferno"
        echo "  - PipeWire logs: journalctl --user -u pipewire -f"
    fi
    if [ "$install_netaudio" = "true" ]; then
        echo "  - netaudio web:  http://localhost:8080"
    fi
    echo ""
    echo "For realtime performance:"
    echo "  - Run 'millisecond' to tune system settings"
    echo "  - Ensure your user is in 'realtime' group: sudo usermod -a -G realtime \$USER"
    echo "  - Check /etc/security/limits.d/audio.conf for realtime limits"
    echo ""
    echo "Inferno GUI:"
    echo "  Launch with: sudo inferno-gui"
    echo "  Or directly:   sudo python3 -m inferno_gui"
    echo "  (Requires root for PTP hardware timestamping)"
}

# Run main
main "$@"
