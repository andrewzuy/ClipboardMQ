#!/usr/bin/env python3
"""
clipboard_sync_server.py

ZeroMQ “middle‑man” server that stores encrypted clipboards per room.
It accepts three actions from clients:
    * push   – store a new value + hash for a room
    * get    – return the last stored ciphertext for a room
    * heartbeat – return the current hash of a room (used by clients to decide if they need to pull)

The server itself never decrypts anything – all cryptography is done on the client side.
"""

import json
import logging
from collections import defaultdict

import zmq

# --------------------------------------------------------------------------- #
# 1️⃣  Configuration
# --------------------------------------------------------------------------- #

SERVER_HOST = "127.0.0.1"

REQ_PORT   = 5555          # REQ/REP (point‑to‑point) socket
PUB_PORT   = 5556          # PUB/SUB socket for broadcasts

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)

# --------------------------------------------------------------------------- #
# 2️⃣  In‑memory store: {room: {"hash": <sha256>, "value": <ciphertext_b64>}}
# --------------------------------------------------------------------------- #

store = defaultdict(lambda: {"hash": "", "value": ""})


def handle_push(msg):
    """Store a new clipboard value for the given room."""
    room   = msg.get("room")
    hash_  = msg.get("hash")
    value  = msg.get("value")          # base64‑encoded ciphertext

    if not (room and hash_ and value):
        return {"status": "error", "msg": "Missing fields in push"}

    store[room]["hash"]   = hash_
    store[room]["value"]  = value
    logging.info(f"Room '{room}': stored new clipboard (hash={hash_[:8]}…)")
    # Broadcast to all subscribers of this room
    pub_socket.send_multipart([room.encode(), value.encode()])
    return {"status": "ok"}


def handle_get(msg):
    """Return the last stored ciphertext for a room."""
    room = msg.get("room")
    if not room:
        return {"status": "error", "msg": "Missing room in get"}

    entry = store[room]
    if entry["value"]:
        logging.debug(f"Room '{room}': sending stored value to client")
        return {"status": "ok", "value": entry["value"]}
    else:
        return {"status": "empty", "msg": f"No clipboard yet for room {room}"}


def handle_heartbeat(msg):
    """Return the current hash of a room."""
    room = msg.get("room")
    if not room:
        return {"status": "error", "msg": "Missing room in heartbeat"}

    entry = store[room]
    logging.debug(f"Room '{room}': heartbeat -> {entry['hash'][:8] if entry['hash'] else 'empty'}")
    return {"status": "ok", "hash": entry["hash"]}


# --------------------------------------------------------------------------- #
# 3️⃣  ZeroMQ sockets
# --------------------------------------------------------------------------- #

context = zmq.Context.instance()

# REP socket – receives REQ from clients
rep_socket = context.socket(zmq.REP)
rep_socket.bind(f"tcp://{SERVER_HOST}:{REQ_PORT}")

# PUB socket – broadcasts new ciphertexts to subscribers
pub_socket = context.socket(zmq.PUB)
pub_socket.bind(f"tcp://{SERVER_HOST}:{PUB_PORT}")

logging.info("Clipboard sync server started")
logging.info(f"  REQ/REP on tcp://{SERVER_HOST}:{REQ_PORT}")
logging.info(f"  PUB   on tcp://{SERVER_HOST}:{PUB_PORT}")


# --------------------------------------------------------------------------- #
# 4️⃣  Main loop
# --------------------------------------------------------------------------- #

def main():
    try:
        while True:
            # Wait for a client request (blocking)
            msg_bytes = rep_socket.recv()
            try:
                msg = json.loads(msg_bytes.decode())
            except Exception as exc:
                logging.error(f"Invalid JSON from client: {exc}")
                rep_socket.send_json({"status": "error", "msg": "Malformed JSON"})
                continue

            action = msg.get("action")
            if action == "push":
                reply = handle_push(msg)
            elif action == "get":
                reply = handle_get(msg)
            elif action == "heartbeat":
                reply = handle_heartbeat(msg)
            else:
                logging.warning(f"Unknown action: {action}")
                reply = {"status": "error", "msg": f"Unknown action '{action}'"}

            rep_socket.send_json(reply)

    except KeyboardInterrupt:
        print("\nShutting down…")
    finally:
        rep_socket.close()
        pub_socket.close()
        context.term()


if __name__ == "__main__":
    main()
