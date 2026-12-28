#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
source "$root/scripts/config-files.sh"

usb=${DESTDIR:-}/usr/share/alsa/ucm2/USB-Audio
if [[ ${1:-} == install && -z ${DESTDIR:-} ]]; then
    if [[ ! -f $usb/Presonus/Revelator-IO-44-HiFi.conf ]] ||
       ! grep -q '/USB-Audio/conf.d/' "$usb/USB-Audio.conf"; then
        echo "ALSA needs the io44 HiFi profile and USB-Audio conf.d support." >&2
        exit 1
    fi
fi

base=$root/ucm2/USB-Audio
sources=("$base"/Presonus/io44/*.conf "$base/conf.d/194f-0424.conf")
targets=()
for src in "${sources[@]}"; do
    targets+=("$usb/${src#"$base"/}")
done
manage_files "$@"
if [[ $1 == uninstall ]]; then
    rmdir --ignore-fail-on-non-empty "$usb/Presonus/io44" 2>/dev/null || true
fi
echo "ALSA profile changes complete. Reconnect the io44 to reload profiles."
