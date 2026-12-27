# Revelator Control

![Revelator Control mixer interface](revelator_manager_screenshot.png)

Control the **PreSonus Revelator io44** mixer and on-device DSP from Linux. The app uses Python 3, PyQt6 and PyUSB. Audio stays on the device and in your usual Linux audio stack.

> This version builds on the original work by [hpmusicante-pixel](https://github.com/hpmusicante-pixel/revelator-io44-linux) and includes improvements made with help from OpenAI Codex.

See [How the USB protocol works](PROTOCOL.md) for the connection sequence, live controls, metering and preset storage.

## Run the AppImage

On x86_64 Linux, open a terminal in the folder containing the AppImage and make it executable.

```bash
chmod +x Revelator-Control-x86_64.AppImage
```

If your user needs USB access, extract and install the bundled [udev rule](udev/99-presonus-revelator.rules) once. It grants all local users read/write access to the matching USB device.

```bash
./Revelator-Control-x86_64.AppImage --appimage-extract 99-presonus-revelator.rules
sudo install -m 0644 squashfs-root/99-presonus-revelator.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
```

After installing the rule, reconnect the io44.

**Connecting can change live audio.** By default, the app tries to disable Voice FX and restores saved settings, including phantom power. [Load from Device](#startup-settings) skips these changes on launch and reconnect. To inspect presets without opening the app, use the [read-only diagnostic](#read-only-diagnostic).

Launch the app as your regular user.

```bash
./Revelator-Control-x86_64.AppImage
```

USB status appears below the headset source controls. After a disconnect, plug the io44 back in and click **Reconnect USB**. Closing the window quits the app and releases USB. Minimize it to keep the app running.

**Menu → Custom Dark Theme** toggles between system and dark themes. The app remembers your choice. On KDE Plasma, the AppImage uses the system Plasma plugin only if available and the Qt versions match exactly. Otherwise it uses bundled Qt defaults.

## Linux Audio Devices (experimental)

With PipeWire and WirePlumber 0.5 (main profile), you can choose individual
playback and recording devices without switching profiles for each combination.
This uses **Pro Audio** and requires `pactl`, `pw-dump` and `pw-metadata`. The optional
UCM files below are independent of this feature.

Pause audio first. Restarting WirePlumber and changing profiles can interrupt
other applications. From the repository root, run the installer as your desktop
user. It respects `XDG_DATA_HOME` and `XDG_CONFIG_HOME`.
After installation or removal, enter **y** to restart WirePlumber immediately.
Press Enter to defer the restart and run `systemctl --user restart wireplumber` later.

```sh
./scripts/wireplumber.sh install
```

Open
**Menu → Linux Audio Devices…** in Revelator Control. Check
**Use dynamic audio devices** to switch to Pro Audio, choose the devices to
expose and click **Apply**. The initial selection is Headphones / Main and
Mic 1. Removing a device can move active streams to another device or stop them.
If you uncheck everything, reopen the same dialog to restore devices.

WirePlumber saves one selection for all matching io44 units and manages the
loopbacks even after the app closes. The raw six-channel playback and
eight-channel capture nodes are internal. Graph tools can still show them.
These settings leave the hardware mixer and USB channel count unchanged.

To switch back, uncheck **Use dynamic audio devices** and click **Apply**.
The app remembers the previous profile per card and falls back to HiFi
if you started in Pro Audio without a saved profile. Then uninstall with

```sh
./scripts/wireplumber.sh uninstall
```

Both the WirePlumber and ALSA scripts stop if a destination file differs from
the repository. Review and back up any local edits before appending `--force`
to overwrite those files on install or remove them on uninstall.

Run `bash tests/pipewire.sh` from the repository root to test the loopbacks
on a private PipeWire server with simulated channels.

## ALSA UCM profiles (optional)

The [io44 profiles](ucm2/USB-Audio/Presonus/io44/Profiles.conf) offer Headphones Only, Headphones + Mic (HiFi), Headphones + Headset Mic, Headphones + Both Mics (separate mono inputs), Mic Only, Headset Mic Only and All Channels. All Channels uses ALSA's supplied `Presonus/Revelator-IO-44-HiFi.conf` for three stereo playback pairs, both mono mics, stereo line input and both stereo stream mixes.

Headphones use USB Playback 1/2. Select **Main Out** as the headset source and use the front-panel Mute button to silence the speakers independently. Changing profiles leaves hardware routing and direct monitoring alone.

Install the profiles system-wide from the repository root. ALSA must provide
the USB-Audio `conf.d` hook and the io44 HiFi file.

```sh
sudo ./scripts/alsa.sh install
```

Reconnect the io44 and select a profile in your sound settings or the
**Configuration** tab of **pavucontrol**. To remove the profiles and restore
ALSA's original selection, run the following command and reconnect the io44.

```sh
sudo ./scripts/alsa.sh uninstall
```

## Mixing and monitoring

Each of the three mixes has its own faders, mutes and master level. Choose **Main Out (Line 1/2)**, **Stream Mix A** or **Stream Mix B** as the headset source. To make a separate headphone mix, select a stream mix and adjust its faders, including **Reverb Ret**.

* **Shared input controls** apply across mixes. Mic 1, Headset and stereo Line In 3/4 have gain, pan, reverb send and Fat Channel bypass. Mic 1 also has +48 V phantom power. The wheel adjusts gain and reverb in 0.1 dB steps. Double-click to restore the control's default, such as center for pan or off for reverb send.
* **Monitor**, **Headphones** and **Mic ↔ Playback** follow the device and are excluded from session recall. Select **Main Out** as the headset source to hear the blend. At center, Mic 1 and Playback use their fader levels. Turning toward −100% attenuates Playback and turning toward +100% attenuates Mic 1. The app adjusts only those two Main Out sends. Keep it running to follow front-panel changes.
* **HW Mute** silences Mic 1, Headset mic or Line 3/4 across mixes without changing the individual mixer mutes. **Mute Headphones** affects only the headphone output. The Monitor indicator follows the io44’s physical Mute button. Use that button to silence the speakers independently of the headphones. Hardware mutes follow the device and are excluded from session recall.
* **Meters** show input, return and output levels with peak hold. The blue bar beside each analog input meter grows downward from 0 to 36 dB as the compressor and limiter reduce gain. Hover for the reading.

### Routing matrix

Click **Routing…** beside the mixer tabs to see all seven sources across Main Out, Stream Mix A and Stream Mix B. Click a cell to switch between **Routed** and **Excluded**, then click **Apply routing**. Cancel discards the edits. Sessions without saved routing start with all routes enabled.

A **×** beside a strip name marks an excluded send. Its fader and mute remain editable. Unmuting, including through Channel Mute Sync, leaves that send at −96 dB. Routing it again uses the current fader, mute, master and blend settings. Input meters still show the source signal.

For example, if a call plays through Virtual A and uses Stream Mix A as its microphone, exclude Virtual A from Stream Mix A to keep the caller’s voice out of the return feed. Leave Virtual A routed to Main Out to hear the caller.

Exclusions affect direct sends only. A microphone can still be heard through **Reverb Return**. Check that row separately. Routing changes affect live audio and are saved with the mixer session. **Load from Device** displays the app’s saved exclusions without sending them at startup. Click **Apply routing** to enforce them on the device.

## Auto Gain

**Turn monitoring down first.** Auto Gain changes preamp gain live, and a quiet signal can lead to high gain. Choose **Auto Gain…** beside the Mic 1 or Headset preset. Press **Start** to begin at 0 dB, then speak or play at your usual loudest level for about five seconds.

- **Peak** targets −3 dBFS using the loudest measured level.
- **RMS** targets −18 dBFS using the average signal power. Loud peaks can still clip.

The device applies the result immediately. **Keep gain** saves it with the mixer session. **Restore original gain** or Escape stops calibration and restores the preamp gain read before starting. If the result stays at 0 dB, check the signal before keeping it. If USB disconnects, check the gain on the device before resuming monitoring. The app cannot restore it while disconnected.

## Fat Channel and reverb

Select **Mic**, **Headset** or **Line 3/4** below the mixer, then choose a processing tab. The tab stays selected when you switch inputs. Drag the divider to resize the editor. Drag a slider, double-click to reset it or type a value in the adjacent box. Edits take effect immediately.

| Tab | Controls and behavior |
| --- | --- |
| Filter & Gate | High-pass filter, gate or expander, threshold, range, attack, release and detector controls. |
| Compressor | Choose Studio, FET or Tube. Studio auto timing uses 10 ms attack and 150 ms release while retaining manual values. A 40 Hz key filter setting disables user filtering. |
| Equalizer | Standard has four individually switchable bands. Vintage and Passive approximate their curves with two shelves and two peaks. Hover over frequency indices for Hz values. |
| Output & Reverb | Limiter and EQ/compressor order apply to the selected channel. Room Size / Decay and Pre-Delay are shared across inputs. |
| Gate + Compressor + Limiter | Preview the steady-state response in that order. Bypassed stages, EQ, filters, sidechain effects and timing are excluded. |

* **Noise gate graph** shows how far Range lowers signals below the amber threshold. Expander mode previews a gradual 2:1 slope capped by Range. The ratio is illustrative.
* **Compressor graph** plots input (horizontal) against estimated steady-state output (vertical) in dB. The dashed diagonal shows unity and the amber line marks threshold. Attack and release affect timing, so they leave the curve unchanged.
* **Combined graph** uses vertical amber lines for gate and compressor thresholds relative to the original input. The horizontal amber line marks the limiter threshold, modeled as a hard output ceiling.

Switching **Type** retains edits per input until you load another preset or restart. Only active models are saved. Some DSP mappings were tested offline against Universal Control 5.1.1. An acknowledgement alone cannot confirm the resulting sound.

## Channel presets

For Mic or Headset, choose **Load Device Presets** beside the input. After the scan, reopen the menu to see **Button**, **User**, **Factory** and **Local** presets. The app caches the scan until reconnect. Use **Save As → Load Local Preset** to load one channel from a file. An asterisk marks edits.

| Action | Effect |
| --- | --- |
| Choose Factory, User or a file | Apply compatible processing to the selected input. Unsupported compressor and EQ models and Voice FX are skipped. |
| Choose Button | Recall one of the selected mic's two front-panel positions. The selection follows physical button changes. |
| Save As → Save Local Preset | Write a local JSON file under `~/.config/revelator_io44/presets/` in `Mic/`, `Headset/` or `Line/`. |
| Store | Save to one of six user slots for Mic or Headset. Factory slots are read-only. |
| Assign | Select a front-panel position, apply the processing live and save an independent copy there. Later edits to a user slot do not update the button. |
| Save As → Export Device Preset | Export a device slot without recalling it. |

**Assign changes live audio.** Button writes have been tested in simulation only. Presets with active Voice FX or unsupported processors can be stored but cannot be assigned. The app asks before overwriting an occupied destination and backs up readable device presets under `~/.config/revelator_io44/backups/`. It verifies device writes by reading the destination again. Allow a few seconds. If verification fails, reconnect and check the destination before retrying.

Channel presets leave mixer levels, gain, pan, phantom power, processing bypass, reverb sends and routing alone. The app saves these separately in `~/.config/revelator_io44/last_state.json`. It skips saved mic edits or selections if the physical button position changed or cannot be confirmed. On startup it converts legacy mixer presets into separate channel files, keeping originals and skipping existing destinations.

## Startup settings

**Menu → Preset Button Mode** sets both Mic and Headset buttons.

- **One Preset** toggles between Button 1 and bypass. Button 2 is unavailable for assignment.
- **Two Presets** (factory default) lets you press to switch presets and hold to bypass.

**Apply Last App Settings** restores the last confirmed mode. **Load from Device** leaves it unchanged. If the io44 doesn't report its mode, the menu labels the last saved setting or factory default as a fallback. If you changed the mode elsewhere, select it again to confirm it on the device.

**Menu → Switch Monitors and Headphones with HW Mute** makes the io44 front-panel Mute button switch outputs while the app is connected. Muting Main Out unmutes headphones, and unmuting Main Out mutes headphones. This option defaults to off and takes effect on the next press.

**Menu → Channel Mute Sync** links subsequent channel mute and unmute clicks across Main Out and both stream mixes. Enabling it leaves existing mutes intact. Master mutes always work independently.

Choose **Menu → Startup** to set what happens on the next launch or USB reconnect.

- **Apply Last App Settings** (default) sends the saved session to the device, including mixer levels and phantom power. Monitor volume, headphone volume and blend follow the hardware.
- **Load from Device** leaves device settings untouched. The panel reads mic gains, Line 3/4 trim, Mic 1 phantom power, mic button presets and FX bypass, monitor and headphone levels, and blend. Other controls, including mixer faders and routing, show app values that may differ from the hardware. Closing without edits preserves the previous saved session.

## Live diagnostics

Open **Menu → Diagnostics** while mixing to see input and output settings, processing IDs, preset slots, status flags and USB polling statistics. **Raw JaSt** shows the current status frame with hexadecimal offsets. Opening the window adds no USB traffic. Counters cover status polls since app launch.

**Copy Report** copies the displayed sample, including raw bytes. **Save Log** writes up to 600 recent samples. The app collects two per second while Diagnostics is open and keeps them in memory until you quit.

Mic gains, Mic 1 +48 V and Line 3/4 trim follow hardware readings. Line trim spans −12 to +12 dB. Older saved values above +12 dB are capped at +12 dB.

**Comp+Lim** shows the gain reduction on the blue meter. **Total GR** also includes the noise gate, so it can be high during silence.

## Read-only diagnostic

Quit the panel to release USB. From the repository root, run one of these commands to inspect device memory without GUI startup or DSP initialization.

```bash
python3 src/revelator_presets.py                         # List all 28 slots
python3 src/revelator_presets.py --slot 16               # First Mic user slot
python3 src/revelator_presets.py --export channels.json  # New file keyed by populated slot ID
```

## Factory reset

**Menu → Factory Reset…** requests the io44’s own reset routine. Turn down monitoring first. Live levels can change and device presets may be lost. Cancel is the default.

After confirmation, the panel reads the 12 user slots and four front-panel positions. It saves populated presets as JSON under `~/.config/revelator_io44/backups/reset-<timestamp>/`. If backup fails, you can cancel or explicitly proceed with an incomplete backup. Local presets and the saved mixer session are kept.

The panel sends the reset command once, releases USB and closes. Startup switches to **Load from Device** so that reopening the panel leaves the device alone. The panel cannot read every mixer setting. Check the hardware before raising monitoring levels or enabling **Apply Last App Settings** again.

This feature was tested in simulation. The exact effect on user presets and button assignments is unverified. If the device does not acknowledge the command, check its state before retrying.

## Keyboard volume knob (optional)

The AppImage volume helper requires `pactl` with JSON support on the host (PipeWire with PulseAudio compatibility or PulseAudio). Use `--volume check` to see which output it will control without changing the volume.

```bash
./Revelator-Control-x86_64.AppImage --volume check
./Revelator-Control-x86_64.AppImage --volume up
./Revelator-Control-x86_64.AppImage --volume down
```

In KDE System Settings → Keyboard → Shortcuts, add two command shortcuts. Replace `/path/to` with the absolute path to the folder containing your AppImage.

| Key | Command |
| --- | --- |
| Volume Up | `/path/to/Revelator-Control-x86_64.AppImage --volume up` |
| Volume Down | `/path/to/Revelator-Control-x86_64.AppImage --volume down` |

Reassign the keys from Audio Volume when prompted. Keep the original Audio Volume actions available so the helper can invoke them via `qdbus6` for other outputs. If KDE's action is unavailable, the helper uses `wpctl` in 5% steps. Leave mute and Shift shortcuts unchanged. To undo, remove the command shortcuts and restore the two Audio Volume defaults.

When the default output is the io44, each step changes the hardware headphone level by 2 percentage points. Monitor volume, blend and desktop volume stay unchanged. The helper uses the running control panel over the session bus or accesses USB directly when the panel is closed. If USB access fails, the command reports an error instead of changing desktop volume.

## Build the AppImage

On x86_64 Linux, install Python 3 with venv and pip, PyQt6 with QtDBus, PyUSB, libusb and curl. The build script expects libusb at `/usr/lib/libusb-1.0.so.0` and downloads PyInstaller and the AppImage tools on first use. From the repository root, run

```bash
bash build-appimage.sh
cd dist
```

Follow the [launch instructions](#run-the-appimage) from this directory.
