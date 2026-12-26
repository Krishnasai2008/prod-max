#!/bin/sh
# Installs or updates pm on Linux and macOS, then starts its guided setup.
#   curl -LsSf https://raw.githubusercontent.com/Krishnasai2008/prod-max/main/install.sh | sh
# Needs no git and no administrator. Settings, for special cases:
#   PM_SOURCE   what to install instead of the main branch (a folder or an address)
#   PM_SETUP    "yes" takes the defaults without asking, "no" skips the setup
set -eu

main() {
    say() { printf '%s\n' "$*"; }
    die() { say "error: $*" >&2; exit 1; }

    case "$(uname -s)" in
        Linux | Darwin) ;;
        *) die "this installer is for Linux and macOS; on Windows use install.ps1 (see SETUP-windows.md)" ;;
    esac
    if [ "$(id -u)" = 0 ] && [ -n "${SUDO_USER:-}" ]; then
        die "run it without sudo: pm installs into your own home folder"
    fi

    source=${PM_SOURCE:-https://github.com/Krishnasai2008/prod-max/archive/refs/heads/main.zip}
    PATH="$HOME/.local/bin:$PATH"
    export PATH

    if ! command -v uv >/dev/null 2>&1; then
        say "Installing uv, which gives pm its own Python (https://docs.astral.sh/uv/)..."
        if command -v curl >/dev/null 2>&1; then
            curl -LsSf https://astral.sh/uv/install.sh | sh
        elif command -v wget >/dev/null 2>&1; then
            wget -qO- https://astral.sh/uv/install.sh | sh
        else
            die "curl or wget is needed"
        fi
        command -v uv >/dev/null 2>&1 || die "uv was installed but isn't on PATH; open a new terminal and run this again"
    fi

    say "Installing pm..."
    # --reinstall: the address stays the same between versions, so uv would keep its cached copy
    uv tool install --force --reinstall --python '>=3.12' "prod-max @ $(address "$source")" || die "uv couldn't install pm"
    bin=$(uv tool dir --bin)
    [ -x "$bin/pm" ] || die "pm isn't in $bin"
    uv tool update-shell >/dev/null 2>&1 || true
    say "$("$bin/pm" --version) is installed."

    # an update: let running services pick up the new code
    "$bin/pm" service restart >/dev/null 2>&1 || true

    case "${PM_SETUP:-ask}" in
        no) ;;
        yes) "$bin/pm" setup --yes ;;
        *)
            # piped into sh, stdin is this script: ask on the terminal itself
            if [ -t 1 ] && (: </dev/tty) 2>/dev/null; then
                "$bin/pm" setup </dev/tty
            else
                say "Next: pm setup"
            fi
            ;;
    esac
    case ":$ORIGINAL_PATH:" in
        *":$bin:"*) ;;
        *) say "Open a new terminal so it finds pm (it is in $bin)." ;;
    esac
}

address() {
    case "$1" in
        *://*) printf '%s' "$1" ;;
        *) printf 'file://%s' "$(cd "$1" && pwd)" ;;
    esac
}

ORIGINAL_PATH=$PATH
main "$@"
