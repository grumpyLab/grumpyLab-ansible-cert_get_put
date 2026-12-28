#!/usr/bin/python3
"""The NAS's web interface: TLS on port 5001, with the certificate that DSM's list assigns to it.

It reads the certificate only at start, and waits for as long as /run/slow says.
"""

import json
import pathlib
import socket
import ssl
import time

ARCHIVE = pathlib.Path("/usr/syno/etc/certificate/_archive")
slow = pathlib.Path("/run/slow")
if slow.exists():
    time.sleep(int(slow.read_text()))
while not (ARCHIVE / "INFO").exists():
    time.sleep(0.2)
[number] = [number for number, entry in json.loads((ARCHIVE / "INFO").read_text()).items() if entry["services"]]
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(ARCHIVE / number / "fullchain.pem", ARCHIVE / number / "privkey.pem")
server = socket.create_server(("127.0.0.1", 5001))
while True:
    connection, peer = server.accept()
    try:
        with context.wrap_socket(connection, server_side=True) as tls:
            tls.recv(1)
    except OSError:
        pass
