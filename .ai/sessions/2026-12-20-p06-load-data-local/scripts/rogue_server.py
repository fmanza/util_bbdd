"""Servidor MySQL falso (solo local) que responde a la primera consulta pidiendo un fichero LOCAL."""
import socket, struct, sys, threading
DECOY = sys.argv[1]
def pkt(seq, payload): return struct.pack("<I", len(payload))[:3] + bytes([seq]) + payload
def read(c):
    h = c.recv(4)
    if len(h) < 4: return None, None
    n = h[0] | h[1] << 8 | h[2] << 16; d = b""
    while len(d) < n: d += c.recv(n - len(d))
    return h[3], d
OK = b"\x00\x00\x00\x02\x00\x00\x00"
def serve(c):
    caps = 0xF7FF | (0x81BF << 16)  # incluye LOCAL_FILES (0x80) y PROTOCOL_41
    hs = (b"\x0a" + b"5.5.5-10.11.0-MariaDB\x00" + struct.pack("<I", 1) + b"abcdefgh\x00" + struct.pack("<H", caps & 0xFFFF)
          + b"\x21" + struct.pack("<H", 2) + struct.pack("<H", caps >> 16) + b"\x15" + b"\x00" * 10 + b"ijklmnopqrst\x00"
          + b"mysql_native_password\x00")
    c.sendall(pkt(0, hs))
    seq, resp = read(c)
    client_caps = struct.unpack("<I", resp[:4])[0]
    print("cliente anuncia LOCAL_FILES:", bool(client_caps & 0x80), flush=True)
    c.sendall(pkt(seq + 1, OK))
    while True:
        seq, q = read(c)
        if q is None: return
        print("consulta recibida:", q[1:80], flush=True)
        if q[0] != 0x03 or not (b"SELECT 1" in q or b"LOAD" in q): c.sendall(pkt(seq + 1, OK)); continue
        c.sendall(pkt(1, b"\xfb" + DECOY.encode()))
        data = b""
        while True:
            s, d = read(c)
            if not d: break
            data += d
        print("FICHERO RECIBIDO:", data[:60], flush=True)
        c.sendall(pkt(s + 1, OK)); return
srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
print("PORT", srv.getsockname()[1], flush=True)
srv.settimeout(20)
c, _ = srv.accept(); c.settimeout(10)
try: serve(c)
except Exception as e: print("servidor:", type(e).__name__, e, flush=True)
