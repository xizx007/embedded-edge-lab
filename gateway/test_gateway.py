import unittest
from unittest.mock import Mock

from demo import demo
from protocol import Framer, enqueue, flush, open_db, packet, receive


class GatewayTest(unittest.TestCase):
    def setUp(self):
        self.db = open_db(":memory:")
        self.addCleanup(self.db.close)

    def test_arbitrary_split_and_coalescing(self):
        payload = {"device": "客厅", "seq": 1, "event": "motion"}
        block = packet(payload)
        for split in range(len(block) + 1):
            decoder = Framer()
            frames = list(decoder.feed(block[:split])) + list(decoder.feed(block[split:] + block))
            self.assertEqual(frames, [payload, payload])

    def test_length_guard(self):
        for length in (0, 4097, 2**32 - 1):
            with self.assertRaises(ValueError):
                list(Framer().feed(length.to_bytes(4, "big")))

    def test_key_includes_device_and_rejects_conflicts(self):
        msg = dict(device="A", seq=1, event="motion")
        self.assertTrue(receive(self.db, msg)[1])
        self.assertFalse(receive(self.db, msg)[1])
        self.assertTrue(receive(self.db, dict(msg, device="B"))[1])
        with self.assertRaises(ValueError):
            receive(self.db, dict(msg, event="window_close"))

    def test_unexpected_ack_preserves_outbox(self):
        enqueue(self.db, "motion")
        sock = Mock()
        for device, seq in (("B", 1), ("A", 2), ("A", True)):
            sock.recv.return_value = packet({"device": device, "ack": seq})
            with self.assertRaises(ValueError):
                flush(self.db, "A", sock)
            self.assertEqual(self.db.execute("SELECT seq FROM pending").fetchall(), [(1,)])

    def test_reconnect(self):
        demo()


if __name__ == "__main__":
    unittest.main()
