import unittest
from binascii import crc_hqx
from device.alarm import TiltAlarm
from device.cloud_link import make_payload
from replay import analyze
from uart import encode, Decoder


class TiltTest(unittest.TestCase):
    def setUp(self):
        self.guard = TiltAlarm(lambda a, b: ((a - b + 2048) % 4096) - 2048)

    def hold(self, start, angle):
        for t in range(start, start + 1000, 100):
            self.assertIsNone(self.guard.update(t % 4096, angle))
        return self.guard.update((start + 1000) % 4096, angle)

    def test_thresholds_wrap_and_dead_band(self):
        self.assertEqual(self.hold(3500, 30), "ALARM_ON")
        self.assertIsNone(self.hold(4600, 25))
        self.assertEqual(self.hold(5700, 20), "ALARM_OFF")

    def test_gap_and_bad_values_break_hold(self):
        self.guard.update(0, 45)
        self.assertIsNone(self.guard.update(1300, 45))
        for t in range(1400, 2200, 100):
            self.guard.update(t, 45)
        self.guard.update(2200, None)
        self.assertEqual(self.hold(2300, 45), "ALARM_ON")
        for v in (None, -1, float("nan"), 181):
            self.assertIsNone(self.hold(0, v))
            self.assertTrue(self.guard.active)

    def test_cloud_omits_invalid_angle(self):
        ids = dict(led=1, tilt=2, alarm=3, temperature=4, angle_valid=5)
        self.assertEqual(make_payload(ids, None, True, 25, False, True),
                         {1: True, 3: True, 4: 25.0, 5: False})

    def test_display_log(self):
        counts, edges = analyze()
        self.assertEqual(counts, {"ok": 79, "clip": 1, "motion": 62})
        self.assertEqual([e[2] for e in edges], [1, 0, 1, 0, 1])
        self.assertEqual(edges[0][:2], (18050, 18600))

    def test_split_noise_and_crc(self):
        self.assertEqual(crc_hqx(b"123456789", 0xffff), 0x29b1)
        packet = encode(1, 65535, b"abc\xaa\x55")
        for i in range(len(packet) + 1):
            d = Decoder()
            out = d.feed(b"noise" + packet[:i]) + d.feed(packet[i:] + encode(2, 0, b""))
            self.assertEqual(out, [(1, 65535, b"abc\xaa\x55"), (2, 0, b"")])
        bad = bytearray(encode(3, 1, b"X"))
        bad[-1] ^= 1
        d = Decoder()
        self.assertEqual(d.feed(bad + packet), [(1, 65535, b"abc\xaa\x55")])
        self.assertEqual(d.bad_crc, 1)

    def test_resync_after_timeout_and_overlength(self):
        d = Decoder()
        header = encode(1, 0, bytes(128))[:8]
        good = encode(2, 9, b"ok")
        self.assertEqual(d.feed(header + good), [])
        self.assertEqual(d.feed(b"", timeout=True), [(2, 9, b"ok")])
        self.assertEqual(d.feed(header[:6] + b"\xff\xff" + good), [(2, 9, b"ok")])
        self.assertEqual(d.bad_headers, 1)


if __name__ == "__main__":
    unittest.main()
