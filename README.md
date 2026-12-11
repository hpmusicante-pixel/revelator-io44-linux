# Revelator IO 44 Control Panel for Linux

A native, zero-latency hardware & DSP mixer control panel for the **PreSonus Revelator IO 44** USB audio interface on Linux, built with **Python 3**, **PyQt6**, and **PyUSB**.

## ✨ Key Features (v1.0.0)

* **Full Hardware Preamp & Input Control:**
  * Rotary **Gain** & **Reverb Send** knobs with mouse-wheel fine stepping (`0.1 dB`) and double-click reset (`0.0 dB`).
  * **+48V Phantom Power** LED switch (Mic 1 XLR) and individual **Fat Channel** bypass switches for **Mic 1**, **Mic 2 (Headset)**, and **Line In 3/4**.
  * Bipolar **Pan** sliders with center snap and double-click reset.
* **3 Independent Output Mixes + True Independent Headset Routing:**
  * **Main Out (Line 1/2)**, **Stream Mix A**, and **Stream Mix B** with dedicated **DCA Master Faders**.
  * **Hardware Headset Bus Selector (`Main Out` / `Stream Mix A` / `Stream Mix B`):** unlocks independent headphone cue mixing directly on the XMOS DSP—including **Reverb Return in headphones**, overcoming a limitation of the official Windows/macOS Universal Control app!
* **60 FPS Ballistic Stereo Metering:**
  * Custom `QPainter` mono/stereo VU meters with smooth ballistic falloff and peak hold for all inputs, returns, and master outputs.
* **Real-Time On-Chip Fat Channel & Master Reverb DSP:**
  * Per-channel **HPF**, **Noise Gate**, **Studio Compressor** (with Makeup Gain), **4-Band Parametric EQ**, and **Limiter**.
  * **Master Reverb DSP** (`Room Size / Decay` & `Pre-Delay`).
* **Preset Manager & System Tray Integration:**
  * Automatic state persistence (`last_state.json`), user presets with dirty-state indicator (`*`), and **System Tray / Taskbar** background mode (`--tray`) with quick preset switching and autostart option.

## 🤖 How This Was Built: Vibe Coding with Gemini

This project is the result of a pure **Vibe Coding** workflow, driven predominantly by **Google Gemini** paired with real-world USB packet captures (`usbmon`) and live hardware testing on Fedora KDE Plasma.

Starting with zero official Linux documentation for the PreSonus Revelator IO 44 vendor-specific USB protocol (`VID 194f`, `PID 0424`), Gemini reverse-engineered the XMOS control transfers, decoded the binary DSP structures (`Appl`, `mprm`, `JaSt`, `Bqdf`, `MBdf`, `cpxt`, `gate`, `vrvb`), wrote the PyQt6 custom widgets and audio biquad math, and iteratively refined every detail based on live audio feedback.

## 🚀 Installation

### 1. Install System Dependencies
* **Fedora:**
  ```bash
  sudo dnf install python3-pyqt6 python3-pyusb
  ```
* **Ubuntu / Debian:**
  ```bash
  sudo apt install python3-pyqt6 python3-usb
  ```
* **Arch Linux:**
  ```bash
  sudo pacman -S python-pyqt6 python-pyusb
  ```

### 2. Run the Installer
```bash
git clone https://github.com
cd revelator-io44-linux
./install.sh
```
*(Unplug and replug your Revelator IO 44 once after installation so the new `udev` rule takes effect).*

## 🗺️ Roadmap (v1.1+)
* Dedicated tab & parameter controls for **Hardware Voice FX** (`Doubler`, `Detune`, `Vocoder`, `Ring Mod`, `Filter/Echo`).
* Stereo channel linking for Line In 3/4.
