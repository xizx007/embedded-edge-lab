"""Qt TCP receiver. Use --check for a headless loopback test."""
import socket
import sqlite3
import sys
from threading import Thread

from PyQt5.QtCore import QCoreApplication, QTimer
from PyQt5.QtNetwork import QHostAddress, QTcpServer
from PyQt5.QtWidgets import QApplication, QPlainTextEdit

from protocol import Framer, enqueue, flush, open_db, packet, receive


def main(check):
    app = QCoreApplication([]) if check else QApplication([])
    server = QTcpServer()
    db = open_db(":memory:" if check else "monitor.db")
    if not check:
        view = QPlainTextEdit()
        view.setWindowTitle("Gateway · TCP 127.0.0.1:19090")
        view.setReadOnly(True)
        view.setMaximumBlockCount(500)
        view.resize(560, 320)
        view.appendPlainText("Listening for gateway events…")
        view.show()

    def connect_peer(peer):
        frames = Framer()

        def read():
            try:
                for item in frames.feed(bytes(peer.readAll())):
                    ack, fresh = receive(db, item)
                    if fresh and not check:
                        view.appendPlainText(f"{item['device']}  #{item['seq']}   {item['event']}")
                    peer.write(packet(ack))
            except (ValueError, sqlite3.Error, RecursionError):
                peer.abort()

        peer.readyRead.connect(read)
        peer.disconnected.connect(peer.deleteLater)
        read()

    def accept():
        while server.hasPendingConnections():
            connect_peer(server.nextPendingConnection())

    server.newConnection.connect(accept)
    if not server.listen(QHostAddress.LocalHost, 0 if check else 19090):
        raise RuntimeError(server.errorString())
    if check:
        port = server.serverPort()
        results = []

        def send():
            with socket.create_connection(("127.0.0.1", port), 3) as sock:
                client = open_db(":memory:")
                enqueue(client, "motion")
                results.append(flush(client, "test", sock))
                client.close()
            app.quit()

        QTimer.singleShot(5000, lambda: app.exit(1))
        QTimer.singleShot(0, lambda: Thread(target=send, daemon=True).start())
    rc = app.exec_()
    if check and (rc or results != [1] or db.execute("SELECT count(*) FROM received").fetchone() != (1,)):
        raise RuntimeError("Qt loopback failed")
    db.close()
    server.close()
    if check:
        print("Qt loopback OK")


if __name__ == "__main__":
    main("--check" in sys.argv)
