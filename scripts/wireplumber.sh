#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
source "$root/scripts/config-files.sh"

if (( EUID == 0 )); then
    echo "Run this script as your desktop user without sudo." >&2
    exit 1
fi
sources=("$root/wireplumber/revelator.lua" "$root/wireplumber/90-revelator.conf")
targets=(
    "${XDG_DATA_HOME:-$HOME/.local/share}/wireplumber/scripts/revelator.lua"
    "${XDG_CONFIG_HOME:-$HOME/.config}/wireplumber/wireplumber.conf.d/90-revelator.conf"
)
manage_files "$@"
if [[ -t 0 ]] && read -r -p "Restart WirePlumber now? This may interrupt audio. [y/N] " reply &&
    [[ ${reply,,} == y || ${reply,,} == yes ]]; then
    systemctl --user restart wireplumber
else
    echo "To apply the changes later, run: systemctl --user restart wireplumber"
fi
