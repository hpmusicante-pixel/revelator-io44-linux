# How Revelator Control talks to the io44

The panel sends settings to the io44 and reads status over USB. It never processes audio samples. For example, dragging a fader changes a send level in the hardware mixer. The meter beside it comes from a separate status request.

This guide describes the Linux implementation, based on USB captures and the behavior of Universal Control. It covers the messages the app uses. Some DSP mappings and button writes have only been exercised offline.

## Opening the device

[RevelatorIO44](src/revelator_usb.py) finds USB device `194f:0424` through PyUSB. It detaches a kernel driver from interface **5** if necessary, claims that interface and selects alternate setting **1**. Requests go to endpoint `0x01` and replies arrive on `0x81`.

What happens next depends on the client.

* **Control panel** — On connect or reconnect, the app issues a series of control reads, drains pending replies and reads device status. **Load from Device** skips DSP initialization, Voice FX changes and saved session writes. **Apply Last App Settings** optionally replays the packet bodies in `~/.config/revelator_io44/unlock_59.json`. The installer supplies no capture file. If present, its contents are sent to the device, so only use a trusted capture. The app attempts to turn off Voice FX, reads initial status and starts polling. The GUI reads button presets, restores saved session settings and waits for a preset request. Loading a mic’s library scans its six user slots before its eight factory slots.
* **[Preset diagnostic](src/revelator_presets.py)** — Claims the interface, drains pending replies and reads preset memory. It skips startup writes and background polling.
* **[Volume helper](src/revelator_volume.py)** — For io44 headphone adjustments, the helper uses the running panel over session D-Bus. When running alone it claims USB, reads the current level, adjusts it and disconnects.

Only one client can claim the interface at a time. Within the panel, a reentrant lock keeps a request and its reply together. Preset operations can hold the same lock across several exchanges to keep the poller from consuming a reply.

## Reading a USB capture

Each application request starts with an eight-byte little-endian header. The first two bytes give the total length including the header, followed by two bytes `01 01` and a four-byte sequence number. The replies checked by the preset code use `01 81` in the same two positions.

The body typically identifies an operation, target, instance and parameter block. Four-character codes appear reversed in a byte dump because they are encoded as little-endian integers.

| Meaning | Logical code | Bytes shown as ASCII |
| --- | --- | --- |
| Read / write / reply | `GetP` / `SetP` / `Rply` | `PteG` / `PteS` / `ylpR` |
| Application target | `Appl` | `lppA` |
| Status | `JaSt` | `tSaJ` |
| Preset memory | `MemP` | `PmeM` |
| Factory reset | `FRst` | `tsRF` |

For example, the poller sends `GetP → Appl → 0 → JaSt`. In a capture, look for `PteGlppA`, four zero bytes and `tSaJ` immediately after the header.

## Factory reset

Universal Control 5.1.1 constructs a `SetP → Appl → 0 → FRst` request. The reset block is eight bytes including the tag and length, with no preset or settings payload. The bundled io44 firmware dispatches it to a handler that sets headphone and main output levels from a −30 dB constant, sets both preamp gains and clears channel linking. Universal Control also processes preset slots separately. The Linux panel sends only the native reset request after backing up presets. It does not write baseline presets or emulate the additional Universal Control steps.

An acknowledgement confirms receipt only. The reset request is never automatically retried. Device preset retention and USB re-enumeration have not been tested.

## Live controls and meters

**Example — moving Mic 1 on Main Out.** The [GUI](src/revelator_gui.py) adds the strip and master levels in dB. With a −6 dB strip, a −3 dB master and the blend centered, the send is −9 dB. Muting either control sets the send to −96 dB. The USB layer writes an `mprm` block for mix 0, input 3. Moving the master recalculates the sends on that mix.

**Routing matrix.** The app stores excluded sends as `input:mix` strings in `excluded_routes` in the session file. It uses the same −96 dB mixer send as mute, independently of the stored fader and mute state. There is no separate hardware assignment command or assignment readback. When applying the matrix, the app sends exclusions before restored routes and checks the acknowledgements, including both Line 3/4 sends. An interrupted stereo write can leave one side changed. Check the mix before resuming audio.

IDs depend on the command. A DSP channel number and a mixer input number can refer to different sources.

| Source | Fat Channel ID | Mixer input ID |
| --- | --- | --- |
| Mic 1 | 0 | 3 |
| Headset | 1 | 4 |
| Line 3/4 | 2 | 6 and 7, written together by one fader |
| Playback, Virtual A, Virtual B | — | 0, 1, 2 respectively |
| Reverb return | — | 5 |

Mix IDs are 0 for Main Out, 1 for Stream Mix A and 2 for Stream Mix B. The headset source selects one of these mixes.

**Status.** The poller waits 30 ms between requests. The GUI updates meters on a separate 16 ms timer and handles decay and peak hold locally. In a valid `JaSt` reply, the app reads the following fields. Float indices start at zero at byte offset 28 of the complete USB frame.

| Location | Interpretation |
| --- | --- |
| Floats 0–19 | Input and output meter pairs |
| Floats 26–34 | Three linear gain factors per input, grouped by Mic 1, Headset and Line 3/4 |
| Bytes 188–195 | Two little-endian uint32 processing IDs |
| Bytes 196–207 | Three unsigned 32-bit integers for Mic slot, Headset slot and mute/bypass flags |
| Floats 45–47 | Headphones, monitor and mic/playback blend |
| Floats 48–49 | Mic and headset gain readings |
| Float 50 | Signed Line 3/4 trim, −12 to +12 dB, also written via application float parameter 3 on channel 2 |
| Byte 236 | Mic 1 phantom power (0 off, 1 on) |

**Gain reduction.** Universal Control multiplies the three linear factors per strip. The panel displays −20 log10 of their product, capped at 96 dB. Mic bypass flags 0x20 and 0x40 force zero reduction. The strip meters use the last two factors of each triplet for compression and limiting. The first factor appears to be the gate based on quiet input readings and the firmware processing order. Isolated hardware tests of the individual stages are still pending.

**Processing IDs.** The observed pair was (3, 4). The bundled firmware handles application integer parameter 12 by updating one selector and setting the other to its complement, then invoking preset selection. This suggests a paired swap (4, 3). Arbitrary assignments to Line or USB inputs were not evident. Diagnostics only displays these IDs. Swapping remains untested.

**Diagnostics.** Three read-only requests for application memory type `Diag` at index 0 returned flags 2 with no payload on the tested device. The diagnostics window samples the normal status stream instead.

**Hardware mutes.** The flag word at byte 204 uses masks 0x02 for Monitor, 0x04 for Headphones, 0x08 for Mic 1, 0x10 for Headset mic and 0x8000 for Line 3/4. Set bits mean muted. Application integer parameter 6 on channel 0 controls headphones. Parameter 7 on channels 0, 1 and 2 controls the three analog inputs respectively. Write 1 to mute or 0 to unmute. The app checks both acknowledgement and status. All four writes were verified by status readback on an io44. The bundled firmware’s application integer handler has no corresponding Main Out mute write. Monitor mute is displayed from status only.

The panel uses blend changes to recalculate Mic 1 and Playback sends on Main Out. Status does not provide a complete copy of the active DSP settings.

## Auto Gain

Use application integer parameter 19 to set Peak (0) or RMS (1), then 15 to start (1) or stop (0). Both writes use the selected input channel, 0 for Mic 1 or 1 for Headset. The bundled firmware shares the mode across inputs. The panel runs one calibration at a time and sets the mode before every run.

The active masks in the flag word at byte 204 are 0x2000 for Mic 1 and 0x4000 for Headset. Watch for activation and subsequent deactivation, then read gain from status floats 48 and 49. Stopping can apply a partial measurement. Cancellation therefore waits for inactive status before writing the original gain with float parameter 3 and verifying readback.

The bundled firmware indicates a five-second window, −3 dBFS peak and −18 dBFS RMS targets, and gain ceilings of 60 and 30 dB respectively for Mic 1 and Headset. A live Mic 1 Peak test confirmed the flag transition and restoration from 0 to 55 dB. That test returned 0 dB, so nonzero calibration results, RMS and Headset remain unverified on hardware.

## From a channel document to live DSP

[Fat Channel](src/revelator_fatchannel.py) keeps a channel document in device units so displaying rounded slider values does not lose preset precision. It translates supported processors into live commands. Unsupported models can remain in the document even when the editor cannot apply them.

[The DSP builders](src/revelator_dsp.py) convert frequencies, gain and timing into device parameters. For example, a high-pass or EQ edit sends an `MBdf` rate table followed by a `Bqdf` coefficient set. The io44 uses the order `[b0, -a1, b1, -a2, b2]`. An acknowledgement confirms receipt. It cannot verify the audible response or reconstruct the original settings.

## Preset memory and front-panel buttons

The [preset code](src/revelator_presets.py) distinguishes two memory areas. Always interpret a slot ID together with its memory tag.

| Area | Mic 1 IDs | Headset IDs | Panel operation |
| --- | --- | --- | --- |
| `PrsM` factory | 0–7 | 8–15 | Read |
| `PrsM` user | 16–21 | 22–27 | Read or Store |
| `Stat` buttons | 0–1 | 2–3 | Read or Assign |

Line presets are local files. The [channel library](src/revelator_library.py) uses JSON on disk. USB memory transfers use a 2,048-byte frame containing a 2,028-byte `MemP` block. Its 29-byte header leaves 1,999 bytes available. The app limits writes to 1,998 bytes per preset. The UBJSON payload uses **big-endian** numeric values inside the little-endian USB frame.

* **Preset Button Mode** uses application integer parameter 17 on channel 0 with a count of 1 or 2. Universal Control maps global parameter 8 (`presetButtonMode`) to this write. On connection, the app requests this parameter with a placeholder of 0. The tested io44 echoed the placeholder, so the app accepts only replies for this parameter with a value of 1 or 2. Writes require an acknowledgement. Physical button behavior has not been verified on hardware.
* **Select a button** sends application integer parameter 16 and checks the active position through `JaSt`. Selection alone does not write preset memory.
* **Store** writes the document to a user slot without selecting it.
* **Assign** selects the target button if needed, sends live DSP packets, checks that the button is still selected and writes `Stat`. The app then checks selection and bypass again. An interrupted assignment can leave live processing changed even if the preset was never committed.

Before writing, the app rereads the destination and checks it against the version presented to the user. Flash can still be busy after acknowledgement. The app retries **reads only** and compares the decoded result with the encoded preset. A timeout leaves the outcome uncertain. Reconnect and inspect the destination before trying another write.

For a read-only walkthrough, see the [README diagnostic](README.md#read-only-diagnostic). The [device write tests](tests/test_device_writes.py) illustrate the expected exchanges using simulated hardware.
