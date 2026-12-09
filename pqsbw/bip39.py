"""BIP39 with 12 words: a phrase from 128 bits of the operating system's randomness, its checksum, and the seed."""
import hashlib
import os
import secrets
import unicodedata

_HERE = os.path.dirname(os.path.abspath(__file__))
WORDS_SHA256 = '2f5eed53a4727b4bf8880d8f3f199efc90e58503646d9ff8eff3a2ed3b24dbda'   # bip-0039/english.txt
_words = None


def wordlist():
    global _words
    if _words is None:
        raw = open(os.path.join(_HERE, 'english.txt'), 'rb').read()
        if hashlib.sha256(raw).hexdigest() != WORDS_SHA256:
            raise RuntimeError('english.txt is not the BIP39 English list')
        _words = raw.decode().split()
        assert len(_words) == 2048
    return _words


def from_entropy(entropy):
    if len(entropy) != 16:
        raise ValueError('12 words need 128 bits')
    bits = int.from_bytes(entropy, 'big') << 4 | hashlib.sha256(entropy).digest()[0] >> 4
    words = wordlist()
    return ' '.join(words[(bits >> (11 * (11 - i))) & 2047] for i in range(12))


def new_phrase():
    return from_entropy(secrets.token_bytes(16))


def normalize(phrase):
    return ' '.join(unicodedata.normalize('NFKD', phrase).lower().split())


def check(phrase):
    """The phrase, normalized, if it has 12 BIP39 words and the right checksum; ValueError if not."""
    words = normalize(phrase).split()
    if len(words) != 12:
        raise ValueError('a phrase has 12 words')
    index = {w: i for i, w in enumerate(wordlist())}
    for n, w in enumerate(words):           # by its place, not the word: a wrong one is mostly one of yours, mistyped
        if w not in index:
            raise ValueError(f'word {n + 1} is not in the BIP39 list')
    bits = sum(index[w] << (11 * (11 - i)) for i, w in enumerate(words))
    entropy = (bits >> 4).to_bytes(16, 'big')
    if bits & 15 != hashlib.sha256(entropy).digest()[0] >> 4:
        raise ValueError('the checksum does not match: a word is wrong')
    return ' '.join(words)


def seed(phrase, passphrase=''):
    """The 64-byte BIP39 seed: PBKDF2-HMAC-SHA512, 2048 rounds, salt 'mnemonic' + passphrase."""
    salt = 'mnemonic' + unicodedata.normalize('NFKD', passphrase)
    return hashlib.pbkdf2_hmac('sha512', check(phrase).encode(), salt.encode(), 2048)
