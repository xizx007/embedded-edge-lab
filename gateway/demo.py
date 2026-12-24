"""Run the sender against a Qt receiver, or simulate a lost ACK over loopback."""
import argparse
import socket
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from protocol import Framer, enqueue, flush, open_db, packet, receive


def receiver(listener, path):
    with closing(open_db(path)) as db:
        for attempt in range(2):
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(3)
                frames = Framer()
                drop = False
                while not drop and (data := conn.recv(4096)):
                    for item in frames.feed(data):
                        reply, inserted = receive(db, item)
                        print(f"PC seq={item['seq']}  {item['event']}  "
                              f"{'stored' if inserted else 'duplicate'}")
                        if attempt == 0:
                            print("PC disconnects before sending the first ACK")
                            drop = True
                            break
                        conn.sendall(packet(reply))


def demo():
    with TemporaryDirectory() as folder, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(5)
        pc, sensor = (Path(folder) / name for name in ("pc.db", "sensor.db"))
        worker = Thread(target=receiver, args=(listener, pc), daemon=True)
        worker.start()
        with closing(open_db(sensor)) as db:
            enqueue(db, "motion")
            enqueue(db, "window_open")
            try:
                with socket.create_connection(listener.getsockname(), 3) as sock:
                    flush(db, "gateway-01", sock)
            except ConnectionError:
                print("Gateway goes offline with two pending events")
            else:
                raise AssertionError("lost ACK was not simulated")
        # Reopen the SQLite file to simulate a gateway restart.
        with closing(open_db(sensor)) as db, socket.create_connection(listener.getsockname(), 3) as sock:
            sent = flush(db, "gateway-01", sock)
            pending = db.execute("SELECT count(*) FROM pending").fetchone()[0]
        worker.join(5)
        with closing(open_db(pc)) as db:
            stored = db.execute("SELECT seq, event FROM received ORDER BY seq").fetchall()
        if worker.is_alive() or sent != 2 or pending or stored != [(1, "motion"), (2, "window_open")]:
            raise AssertionError("recovery failed")
        print("Recovered: 2 ACKs, 2 unique events, 0 pending")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--qt", action="store_true", help="send to running monitor.py")
    options = parser.parse_args()
    if options.qt:
        with closing(open_db("gateway.db")) as db:
            enqueue(db, "motion")
            enqueue(db, "window_open")
            with socket.create_connection(("127.0.0.1", 19090), 3) as sock:
                print("Acknowledged:", flush(db, "gateway-01", sock))
    else:
        demo()
