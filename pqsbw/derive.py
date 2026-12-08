"""Vault n from the seed: derivation version 1.

A SegWit PQSB lock with tags (qsb2/p2wsh_tags.py) is fixed by its secret numbers: the scalars s_j and the ordinary
key. p2wsh.Lock.generate draws them from the operating system. Here the same recipe draws them from a stream that
belongs to one vault:

    seed        BIP39 seed of the 12 words (64 bytes)
    vault key   HMAC-SHA512(key = seed, message = "pqsb-wallet/v1/p2wsh-tags/80/<network>/<n>")
    stream      HMAC-SHA256(key = vault key, message = counter as 8 bytes, big endian), counter 0, 1, 2, ...
    below(m)    the fewest whole bytes that hold m - 1, masked to its bit length, read big endian; a value of m or
                more is thrown away and the next bytes are read (no bias)
    order       Fisher-Yates over the cells 0 .. N - 1, from the last place down, as Python's random.shuffle does
    scalars     lo + cell * width + below(spread), in the order of the cells
    key         1 + below(q - 1)

lo, width and spread are p2wsh.Lock.generate's. The network is in the message, so the same words give other vaults
on regtest, signet and mainnet. Changing anything here gives other vaults: what a version derives must never
change once a vault of it holds bitcoin.
"""
import hashlib
import hmac

from . import PQSB_APP  # noqa: F401  (puts qsb2 on the path)
from qsb2 import ecc, predicate as pr, p2wsh_tags
from qsb2.tx import p2wsh_address

from .config import qsb2_network

SCHEME = 'pqsb-wallet/v1'
LOCK = 'p2wsh-tags'
LEVEL = 80


class Stream:
    """HMAC-SHA256 in counter mode, keyed by one vault's key."""

    def __init__(self, key):
        self.key, self.counter, self.buf = key, 0, b''

    def take(self, n):
        while len(self.buf) < n:
            self.buf += hmac.new(self.key, self.counter.to_bytes(8, 'big'), hashlib.sha256).digest()
            self.counter += 1
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def below(self, m):
        """Uniform in 0 .. m - 1."""
        if m < 1:
            raise ValueError('below() needs m >= 1')
        k = (m - 1).bit_length()
        if k == 0:
            return 0
        size, mask = (k + 7) // 8, (1 << k) - 1
        while True:
            x = int.from_bytes(self.take(size), 'big') & mask
            if x < m:
                return x

    def shuffle(self, x):
        for i in range(len(x) - 1, 0, -1):
            j = self.below(i + 1)
            x[i], x[j] = x[j], x[i]


def vault_key(seed, network, index):
    if not 0 <= index < 2 ** 31:
        raise ValueError('a vault number is 0 to 2^31 - 1')
    message = f'{SCHEME}/{LOCK}/{LEVEL}/{network}/{index}'.encode()
    return hmac.new(seed, message, hashlib.sha512).digest()


def vault(seed, network, index):
    """The lock of vault `index`: p2wsh.Lock.generate's recipe with the vault's stream for the operating system."""
    limits, n, sched, sizes, cap = p2wsh_tags.LEVELS[LEVEL]
    rng = Stream(vault_key(seed, network, index))
    L = pr.bounds(max(limits))[1]
    lo, hi = L + 1, (ecc.N - 1) // 2 - L
    width = (hi - lo + 1) // n
    spread = width - 2 * L - 1
    if spread < 1 << 200:
        raise ValueError('the cells are too narrow for this number of entries and limit')
    cells = list(range(n))
    rng.shuffle(cells)
    scalars = [lo + c * width + rng.below(spread) for c in cells]
    key = 1 + rng.below(ecc.N - 1)
    return p2wsh_tags.TagLock(scalars, key, limits, sched, sizes, cap)   # its constructor checks the setup rules


def script_pubkey(lock):
    return b'\x00\x20' + hashlib.sha256(lock.script).digest()


def address(lock, network):
    return p2wsh_address(qsb2_network(network), lock.script)
