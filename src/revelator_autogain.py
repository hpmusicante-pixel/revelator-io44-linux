"""One device-managed calibration. The normal JaSt poller drives progress."""
import time


class AutoGain:
    def __init__(self, hw, channel):
        if channel not in (0, 1):
            raise ValueError("Auto Gain requires Mic 1 or Headset")
        self.hw = hw
        self.channel = channel
        self.original = None
        self.started = None
        self.seen_active = False
        self.finished_at = None
        self.restored = False

    def _read(self):
        self.hw.poll_once()
        status = self.hw.gain_status
        if status is None:
            raise RuntimeError("No gain status from io44")
        _, active, gains = status
        gain = gains[self.channel]
        if not 0 <= gain <= (60, 30)[self.channel]:
            raise RuntimeError("Invalid gain reading from io44")
        return active, gain

    def start(self, mode):
        with self.hw.lock:
            active, self.original = self._read()
            if any(active):
                raise RuntimeError("Another calibration is active")
            self.hw.set_auto_gain(self.channel, 19, mode)
            self.started = time.monotonic()
            self.hw.set_auto_gain(self.channel, 15, 1)

    def result(self):
        if not self.hw.connected:
            raise RuntimeError("USB disconnected during calibration")
        now = time.monotonic()
        if now - self.started > 8:
            raise RuntimeError("Auto Gain timed out")
        status = self.hw.gain_status
        if status is None or now - status[0] > 1:
            raise RuntimeError("Lost gain status during calibration")
        stamp, active, gains = status
        if stamp <= self.started:
            return None
        if active[self.channel]:
            self.seen_active = True
            self.finished_at = None
        elif not self.seen_active:
            if now - self.started > 1:
                raise RuntimeError("io44 did not start Auto Gain")
        elif stamp - self.started < 4.5:
            raise RuntimeError("Auto Gain stopped early")
        elif self.finished_at is None:
            self.finished_at = stamp
        elif stamp - self.finished_at >= .15:
            gain = gains[self.channel]
            if not 0 <= gain <= (60, 30)[self.channel]:
                raise RuntimeError("Invalid Auto Gain result")
            return gain
        return None

    def verify(self, expected):
        with self.hw.lock:
            active, gain = self._read()
            if any(active) or abs(expected - gain) >= .1:
                raise RuntimeError("The live gain changed. Check the device before saving.")

    def restore(self):
        # Stopping can commit the partial measurement. Restore only after stop.
        with self.hw.lock:
            try:
                self.hw.set_auto_gain(self.channel, 15, 0)
            except (OSError, RuntimeError):
                # An ACK can be lost. Check actual device state below.
                pass
            for _ in range(4):
                time.sleep(.04)
                try:
                    active, _ = self._read()
                except (OSError, RuntimeError):
                    continue
                if not active[self.channel]:
                    break
            else:
                raise RuntimeError("Could not confirm Auto Gain stopped")
            self.hw.set_mic_gain(self.channel, self.original)
            for _ in range(4):
                time.sleep(.04)
                try:
                    self.verify(self.original)
                except (OSError, RuntimeError):
                    continue
                self.restored = True
                return
            raise RuntimeError("Could not verify original gain")
