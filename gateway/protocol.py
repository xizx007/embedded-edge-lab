"""Length-prefixed JSON, single-device outbox and idempotent PC inbox."""
import json
import sqlite3
import struct

LIMIT = 4096


def packet(value):
    raw = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(raw) > LIMIT:
        raise ValueError("packet too large")
    return struct.pack("!I", len(raw)) + raw


class Framer:
    def __init__(self):
        self.buf = bytearray()

    def feed(self, data):
        self.buf.extend(data)
        while len(self.buf) >= 4:
            n, = struct.unpack_from("!I", self.buf)
            if not 0 < n <= LIMIT:
                raise ValueError("bad length")
            if len(self.buf) < 4 + n:
                return
            item = json.loads(self.buf[4:4+n].decode("utf-8"))
            if not isinstance(item, dict):
                raise ValueError("expected JSON object")
            del self.buf[:4+n]
            yield item


def open_db(path):
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS pending (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS received (
            device TEXT NOT NULL, seq INTEGER NOT NULL, event TEXT NOT NULL,
            PRIMARY KEY (device, seq));
    """)
    return db


def enqueue(db, event):
    if event not in ("motion", "window_open", "window_close"):
        raise ValueError("unknown event")
    with db:
        return db.execute("INSERT INTO pending(event) VALUES (?)", (event,)).lastrowid


def receive(db, item):
    device, seq, event = (item.get(key) for key in ("device", "seq", "event"))
    if not isinstance(device, str) or not 1 <= len(device) <= 64:
        raise ValueError("bad device")
    if type(seq) is not int or not 0 < seq < 2**63 or event not in ("motion", "window_open", "window_close"):
        raise ValueError("bad event")
    with db:
        cur = db.execute("INSERT OR IGNORE INTO received VALUES (?, ?, ?)", (device, seq, event))
        if not cur.rowcount:
            previous, = db.execute("SELECT event FROM received WHERE device=? AND seq=?",
                                   (device, seq)).fetchone()
            if previous != event:
                raise ValueError("conflicting replay")
    return {"device": device, "ack": seq}, bool(cur.rowcount)


def flush(db, device, sock):
    """One in flight. On disconnect discard the socket and keep the row."""
    frames = Framer()
    sent = 0
    while True:
        row = db.execute("SELECT seq, event FROM pending ORDER BY seq LIMIT 1").fetchone()
        if row is None:
            return sent
        seq, event = row
        sock.sendall(packet({"device": device, "seq": seq, "event": event}))
        while True:
            data = sock.recv(4096)
            if not data:
                raise ConnectionError("peer closed before ACK")
            replies = list(frames.feed(data))
            if replies:
                break
        if (len(replies) != 1 or type(replies[0].get("ack")) is not int
                or replies[0] != {"device": device, "ack": seq}):
            raise ValueError("unexpected ACK")
        with db:
            db.execute("DELETE FROM pending WHERE seq=?", (seq,))
        sent += 1
