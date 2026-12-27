#!/usr/bin/env bash
# Run from the repository root with bash tests/pipewire.sh
set -eu
HOME=$(mktemp -d)
export HOME PIPEWIRE_RUNTIME_DIR="$HOME"
export XDG_RUNTIME_DIR=$HOME XDG_CONFIG_HOME=$HOME/config XDG_DATA_HOME=$HOME/data XDG_STATE_HOME=$HOME/state
unset PIPEWIRE_REMOTE PIPEWIRE_CORE DBUS_SESSION_BUS_ADDRESS
mkdir -p $HOME/config/wireplumber/wireplumber.conf.d $HOME/data/wireplumber/scripts
cp wireplumber/*.conf $HOME/config/wireplumber/wireplumber.conf.d/
echo "wireplumber.profiles = { main = { monitor.alsa = disabled monitor.bluez = disabled monitor.v4l2 = disabled monitor.libcamera = disabled } }" >$HOME/config/wireplumber/wireplumber.conf.d/99-test.conf
cp wireplumber/*.lua $HOME/data/wireplumber/scripts/
pipewire >$HOME/pw 2>&1 & p=$!
sleep .3
wireplumber >$HOME/wp 2>&1 & w=$!
trap 'kill "$w" "$p" 2>/dev/null || true; wait; rm -rf -- "$HOME"' EXIT
sleep .7
pw-metadata -n revelator
PYTHONPATH=src python -c "from revelator_audio import selection; assert selection() == '10010000'"
pw-cli create-node adapter '{ factory.name=support.null-audio-sink node.name=testout media.class=Audio/Sink/Internal audio.position=[ AUX0 AUX1 AUX2 AUX3 AUX4 AUX5 ] revelator.direction=playback object.linger=true }'
# The null sink used as a source consumes the first position internally.
pw-cli create-node adapter '{ factory.name=support.null-audio-sink node.name=testin media.class=Audio/Source/Internal audio.position=[ AUX8 AUX0 AUX1 AUX2 AUX3 AUX4 AUX5 AUX6 AUX7 ] revelator.direction=capture object.linger=true }'
sleep .3
pw-metadata -n revelator 0 ports 11111111 Spa:String
sleep .4
links=$(pw-link -l)
for channel in {0..5}; do
    grep -q "<- revelator.*split:output_AUX$channel$" <<<"$links"
done
for channel in {0..7}; do
    grep -q "<- testin:capture_AUX$channel$" <<<"$links"
done
pw-metadata -n revelator 0 ports 00000000 Spa:String
sleep .4
if pw-link -o | grep '^revelator'; then exit 1; fi
PYTHONPATH=src python -c "from revelator_audio import selection; assert selection() == '00000000'"
