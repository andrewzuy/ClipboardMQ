# Clipboard‑Sync – A ZeroMQ‑powered, end‑to‑end encrypted clipboard synchroniser  

> **TL;DR**  
> Copy something on one machine → it magically appears in your clipboard on every other machine that shares the same *room*.

This tiny project demonstrates how to build a simple, secure clipboard synchronisation service using:

* **ZeroMQ** – fast, message‑oriented transport (PUB/SUB + REQ/REP).  
* **AES‑256 GCM** – modern authenticated encryption (no plaintext ever leaves the client).
* **Python 3.11+** – pure‑Python implementation, no external build steps.
---

## 1. Overview

```
┌─────────────────────┐        ┌─────────────────────┐
│      Client A       │        │      Client B       │
│  (pyperclip + client)│ <──>   │  (pyperclip + client)
└────────────┬────────┘        └────────────┬────────┘
             │                              │
             │ REQ/REP (push / heartbeat / get) │
             ▼                              ▼
                 ┌─────────────────────┐
                 │   Server (ZeroMQ)   │
                 ├─────────────────────┤
                 │  In‑memory store    │  <-- room → {hash, value}
                 │  PUB socket         │  <-- broadcasts new ciphertexts
                 └──────────────┬──────┘
                                │
                        PUB/SUB (room topic)
```

* **Server**:  
  * Keeps the latest encrypted clipboard per “room”.  
  * Never decrypts data – it only forwards the base‑64 encoded ciphertext.  
  * Offers three RPC actions:
    * `push` – store a new value for a room.  
    * `get` – return the last stored ciphertext.  
    * `heartbeat` – return the current hash of the room (so clients know whether they need to pull).

* **Client**:  
  * Watches your local clipboard with `pyperclip`.  
  * When you copy something, it encrypts it and pushes it to the server.  
  * Periodically heartbeats the server; if a mismatch is detected it pulls the latest value.  
  * Subscribes to the room topic on the PUB socket – any remote push will be broadcasted instantly.

---

## 2. Getting Started

### Prerequisites

* Python 3.11 or newer
* `pip install pyperclip pycryptodome zmq`

> The code is pure‑Python, so no compilation steps are required.

### Environment Variables (recommended)

```bash
export CLIP_KEY="your-super-secret-passphrase"
```

If you skip this step the client will fall back to the hard‑coded default `"my_secret_password"` – **do not use that in production!**

### Run a Server

```bash
python server.py
# Output:
# 12:00:01 INFO Clipboard sync server started
# 12:00:01 INFO   REQ/REP on tcp://127.0.0.1:5555
# 12:00:01 INFO   PUB   on tcp://127.0.0.1:5556
```

### Run One or More Clients

```bash
python client.py
# Output:
# 12:00:05 INFO Clipboard sync client started – press Ctrl‑C to exit
```

Open a second terminal and run the same command again (or on another machine that can reach `localhost`/the server’s IP).  
Copy something on one machine → it appears in the clipboard of all clients within the same room.

> **Room**: Each client can join a different logical channel by changing the `ROOM` constant.  
> E.g., `ROOM = "project-x"` will keep that room isolated from other rooms.

---

## 3. Architecture & Design Choices

| Component | Why this design? |
|-----------|------------------|
| **ZeroMQ PUB/SUB** | Low‑latency, no need for a dedicated message broker. |
| **REQ/REP** | Simple request–response pattern for push/get/heartbeat; guarantees that the client gets an acknowledgement before sending another command. |
| **In‑memory store** | Fast, stateless (no persistence). For demo purposes – you could swap it out for Redis or a small SQLite DB if you need durability. |
| **AES‑GCM** | Authenticated encryption; any tampering will raise `ValueError` on decryption. |
| **Static salt** | Simplifies key derivation for a toy project. In production use per‑room salts + secure storage. |
| **No TLS** | ZeroMQ can be wrapped with CurveZMQ or run behind an encrypted tunnel (e.g., stunnel, ssh). For local dev this is fine. |

---

## 4. Security & Privacy

1. **End‑to‑end encryption** – the server only ever sees ciphertext.  
2. **Authenticated encryption** – integrity checks prevent silent data corruption.  
3. **No clear text in transit** – everything is encrypted before being sent over the network.  
4. **Key management** – keep `CLIP_KEY` secret, rotate if needed.  

> *If you plan to run this on a public network, wrap ZeroMQ sockets with TLS or use an SSH tunnel.*

---

## 5. Extending & Productionising

| Feature | How to add |
|---------|------------|
| **Persistent storage** | Replace `store = defaultdict(...)` with Redis/SQLite; serialize the dict as JSON. |
| **Per‑room salts / unique keys** | Generate a random salt per room and store it alongside the hash/value. Use PBKDF2 with that salt. |
| **TLS / CurveZMQ** | ZeroMQ supports authentication mechanisms – look at `zmq.auth`. |
| **Dockerisation** | Write a simple Dockerfile exposing ports 5555/5556; mount secret volumes for passwords. |
| **Monitoring** | Add Prometheus metrics (e.g., number of pushes, errors). |
| **GUI / CLI Enhancements** | Wrap the client logic in a small TUI or add command‑line flags
