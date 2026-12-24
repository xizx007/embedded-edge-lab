"""Shared between the EG800Z sampling loop and host-side tests."""


class TiltAlarm:
    def __init__(self, ticks_diff, on=30.0, off=20.0, hold_ms=1000, max_gap_ms=300):
        if not (0 <= off < on <= 180 and hold_ms > 0 and max_gap_ms > 0):
            raise ValueError("invalid alarm thresholds or timing")
        self.diff = ticks_diff  # utime.ticks_diff handles counter wrap on the board.
        self.on, self.off = on, off
        self.hold, self.max_gap = hold_ms, max_gap_ms
        self.active = False
        self.since = self.previous = None

    def update(self, now, angle):
        """Return the edge name once. Missing samples never clear an active alarm."""
        if self.previous is not None:
            gap = self.diff(now, self.previous)
            if gap < 0 or gap > self.max_gap:
                self.since = None
        self.previous = now
        valid = angle is not None and 0 <= angle <= 180
        if not valid or not (angle <= self.off if self.active else angle >= self.on):
            self.since = None
        elif self.since is None:
            self.since = now
        elif self.diff(now, self.since) >= self.hold:
            self.active = not self.active
            self.since = None
            return "ALARM_ON" if self.active else "ALARM_OFF"
        return None
