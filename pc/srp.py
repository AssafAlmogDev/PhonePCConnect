"""SRP-6a (RFC 5054, 3072-bit group, SHA-256): prove both sides know the same code without giving away anything that
would let a listener, or somebody in the middle, try codes on their own. Every guess needs a new connection."""
import hashlib
import os
import unicodedata

N = int(
    "ffffffffffffffffc90fdaa22168c234c4c6628b80dc1cd129024e088a67cc74020bbea63b139b22514a08798e3404dd"
    "ef9519b3cd3a431b302b0a6df25f14374fe1356d6d51c245e485b576625e7ec6f44c42e9a637ed6b0bff5cb6f406b7ed"
    "ee386bfb5a899fa5ae9f24117c4b1fe649286651ece45b3dc2007cb8a163bf0598da48361c55d39a69163fa8fd24cf5f"
    "83655d23dca3ad961c62f356208552bb9ed529077096966d670c354e4abc9804f1746c08ca18217c32905e462e36ce3b"
    "e39e772c180e86039b2783a2ec07a28fb5c55df06f4c52c9de2bcbf6955817183995497cea956ae515d2261898fa0510"
    "15728e5a8aaac42dad33170d04507a33a85521abdf1cba64ecfb850458dbef0a8aea71575d060c7db3970f85a6e1e4c7"
    "abf5ae8cdb0933d71e8c94e04a25619dcee3d2261ad2ee6bf12ffa06d98a0864d87602733ec86a64521f2b18177b200c"
    "bbe117577a615d6c770988c0bad946e208e24fa074e5ab3143db5bfce0fd108e4b82d120a93ad2caffffffffffffffff"
    , 16)
G, SIZE = 5, 384


def pad(n):
    return n.to_bytes(SIZE, "big")


def num(*parts):
    return int.from_bytes(hashlib.sha256(b"".join(parts)).digest(), "big")


K = num(pad(N), pad(G))


def clean(code):
    return unicodedata.normalize("NFC", code).strip()


def x_of(salt, code):
    return num(salt, clean(code).encode())


class Server:
    def __init__(self, code):
        self.salt = os.urandom(16)
        self.v = pow(G, x_of(self.salt, code), N)
        self.b = int.from_bytes(os.urandom(48), "big")
        self.B = pad((K * self.v + pow(G, self.b, N)) % N)

    def secret(self, a_bytes):
        a, u = int.from_bytes(a_bytes, "big"), num(a_bytes, self.B)
        if a % N == 0 or u == 0:
            raise PermissionError("bad key")
        return hashlib.sha256(pad(pow(a * pow(self.v, u, N), self.b, N))).digest()
