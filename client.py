#!/usr/bin/env python3
"""
clipboard_sync_client.py

Client side of the ZeroMQ clipboard synchroniser.
"""

# --------------------------------------------------------------------------- #
# 1️⃣  Imports & configuration
# --------------------------------------------------------------------------- #

import base64
import hashlib
import json
import logging
import os
import sys
import time

import pyperclip
import zmq
from Crypto.Cipher import AES
from Crypto.Protocol.KDF import PBKDF2
from Crypto.Random import get_random_bytes

# --------------------------------------------------------------- #
# 1.1  User‑configurable constants (adjust for your network)
# --------------------------------------------------------------- #

SERVER_HOST = "localhost"     # change to the server's IP if remote
REQ_PORT   = 5555             # REQ/REP – push / heartbeat / pull
PUB_PORT   = 5556             # PUB/SUB – broadcast updates

ROOM       = "one"            # <‑‑ change this to join a different room
PASSWORD   = os.getenv("CLIP_KEY") or "my_secret_password"  # replace / keep env‑var

# --------------------------------------------------------------- #
# 1.2  Logging configuration
# --------------------------------------------------------------- #

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)

# --------------------------------------------------------------------------- #
# 2️⃣  Crypto helpers – AES‑256 GCM (Python 3.11+ has built‑in)
# --------------------------------------------------------------------------- #

def derive_key(password: str) -> bytes:
    """Derive a 32‑byte key from the password using PBKDF2‑HMAC‑SHA512."""
    salt = b"clipboard-sync-salt"           # static salt – fine for demo
    return PBKDF2(password, salt, dkLen=32, count=200_000)

AES_KEY = derive_key(PASSWORD)

def encrypt(plaintext: str) -> str:
    """Return a base64‑encoded ciphertext (nonce + tag + payload)."""
    nonce = get_random_bytes(12)                     # 96‑bit nonce for GCM
    cipher = AES.new(AES_KEY, AES.MODE_GCM, nonce=nonce)
    ct, tag = cipher.encrypt_and_digest(plaintext.encode())
    token = base64.b64encode(nonce + tag + ct).decode()
    return token

def decrypt(token_b64: str) -> str:
    """Decode the base64 ciphertext and return clear text."""
    raw = base64.b64decode(token_b64)
    nonce, tag, ct = raw[:12], raw[12:28], raw[28:]
    cipher = AES.new(AES_KEY, AES.MODE_GCM, nonce=nonce)
    plaintext = cipher.decrypt_and_verify(ct, tag).decode()
    return plaintext

# --------------------------------------------------------------------------- #
# 3️⃣  ZeroMQ sockets
# --------------------------------------------------------------------------- #

context = zmq.Context.instance()

# REQ socket – for heartbeat / push / pull requests
req_socket = context.socket(zmq.REQ)
req_socket.connect(f"tcp://{SERVER_HOST}:{REQ_PORT}")

# SUB socket – to receive broadcasts from the server (room‑specific)
sub_socket = context.socket(zmq.SUB)
sub_socket.connect(f"tcp://{SERVER_HOST}:{PUB_PORT}")
sub_socket.setsockopt_string(zmq.SUBSCRIBE, ROOM)

# --------------------------------------------------------------------------- #
# 4️⃣  Helper: pull latest ciphertext from the server
# --------------------------------------------------------------------------- #

def pull_latest_value(room: str) -> str | None:
    """Ask the server for the last encrypted clipboard of *room*."""
    req_socket.send_json({"action": "get", "room": room})
    reply = req_socket.recv_json()

    if reply.get("status") != "ok":
        logging.warning(f"Server returned error while pulling value: {reply}")
        return None

    return reply.get("value")


# --------------------------------------------------------------------------- #
# 5️⃣  Main loop
# --------------------------------------------------------------------------- #

def main():
    # Initial state
    local_clipboard = pyperclip.paste()
    local_hash = hashlib.sha256(local_clipboard.encode()).hexdigest()

    hb_interval = 5          # seconds between heartbeats
    last_hb = time.time()

    logging.info("Clipboard sync client started – press Ctrl‑C to exit")

    while True:
        try:
            # ----------------------------------------------------------- #
            # 5.1  Handle incoming broadcasts (SUB) – apply remote changes
            # ----------------------------------------------------------- #
            try:
                topic, payload_b64 = sub_socket.recv_multipart(flags=zmq.NOBLOCK)
                if topic.decode() != ROOM:
                    continue

                new_text = decrypt(payload_b64.decode())
                # If the text differs from what we already have,
                # overwrite our local clipboard.
                if new_text != pyperclip.paste():
                    logging.info("Received update via PUB/SUB – applying locally")
                    pyperclip.copy(new_text)
                    local_clipboard = new_text
                    local_hash = hashlib.sha256(local_clipboard.encode()).hexdigest()
            except zmq.Again:
                pass  # no broadcast this cycle

            # ----------------------------------------------------------- #
            # 5.2  Periodic heartbeat – ask server for current hash
            # ----------------------------------------------------------- #
            now = time.time()
            if now - last_hb >= hb_interval:
                req_socket.send_json({"action": "heartbeat", "room": ROOM})
                reply = req_socket.recv_json()
                server_hash = reply.get("hash", "")

                if server_hash and server_hash != local_hash:
                    logging.info(
                        f"Hash mismatch (local {local_hash[:8]} vs server {server_hash[:8]}) – pulling new value"
                    )
                    payload_b64 = pull_latest_value(ROOM)
                    if payload_b64 is not None:
                        try:
                            plaintext = decrypt(payload_b64.encode())
                            pyperclip.copy(plaintext)

                            # Update local state to match the server
                            local_clipboard = plaintext
                            local_hash = server_hash
                            logging.info("Pulled and applied new clipboard from server")
                        except Exception as exc:
                            logging.error(f"Failed to decrypt pulled value: {exc}")

                last_hb = now

            # ----------------------------------------------------------- #
            # 5.3  Detect local clipboard changes – push if needed
            # ----------------------------------------------------------- #
            current_clipboard = pyperclip.paste()
            current_hash = hashlib.sha256(current_clipboard.encode()).hexdigest()

            if current_clipboard != local_clipboard:
                # Clipboard changed locally – send it to the server
                logging.info("Local clipboard change detected – pushing to server")
                ciphertext_b64 = encrypt(current_clipboard)

                req_socket.send_json(
                    {
                        "action": "push",
                        "room": ROOM,
                        "hash": current_hash,
                        "value": ciphertext_b64,
                    }
                )
                reply = req_socket.recv_json()
                if reply.get("status") != "ok":
                    logging.warning(f"Server rejected push: {reply}")

                # Update our local state
                local_clipboard = current_clipboard
                local_hash = current_hash

            time.sleep(0.1)  # tiny sleep to avoid busy‑looping

        except KeyboardInterrupt:
            print("\nBye!")
            break
        except Exception as exc:          # pragma: no cover – defensive
            logging.exception(f"Unexpected error: {exc}")
            time.sleep(1)

    # Clean up
    req_socket.close()
    sub_socket.close()
    context.term()


if __name__ == "__main__":
    main()
