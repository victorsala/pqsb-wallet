"""The files of a wallet folder, fixed: python3 -m tests.test_format

tests/wallet_format/<version> is a regtest wallet as that version wrote it: BIP39's public test words, worth nothing,
and never to be paid (the same words in a wallet that reads a chain would spend its vaults). In each, vaults/0.json is
a spend adopted after an import, vaults/1.json one signed there, to two addresses. A folder is never edited: a new
format gets a new one, and this code must still read every one.

0.8.8 kept the words in seed.json; 0.9.0 keeps only a check of them, in wallet.json. Typing the right words into a
folder of 0.8.8 makes it the folder of 0.9.0, byte for byte. A folder of 0.9.0 is read, and written back the same.
No node: only the files, and PQSB for the addresses."""
import json
import os
import shutil
import tempfile

from pqsbw import bip39
from pqsbw.core.store import FileStore
from pqsbw.wallet import Wallet, WalletError

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'wallet_format')
V088, V090 = (os.path.join(HERE, v) for v in ('0.8.8', '0.9.0'))
WORDS = ' '.join(['abandon'] * 11 + ['about'])
ADDRESS = {0: 'bcrt1q8x9g6m5kx70ajgl6jpfsdspvu90gf66kq5uv406qxlfktw3yneysh96x5d',
           1: 'bcrt1q2p6udt67dwxq6m6jpspm3lx4743lurynh5h9psa5wq6vcnman74s80fzq2'}


def raw(folder, name):
    with open(os.path.join(folder, name), 'rb') as f:
        return f.read()


def files(folder):
    """Every file of a wallet folder, by its path in it."""
    return sorted(os.path.relpath(os.path.join(top, n), folder) for top, _, names in os.walk(folder) for n in names)


def same(folder, example):
    assert files(folder) == files(example), (files(folder), files(example))
    for name in files(example):
        assert raw(folder, name) == raw(example, name), f'{name} is not written as {os.path.basename(example)} wrote it'


def keys(name, version='0.9.0'):
    """The keys of a file of an example, in their order: what the wallet writes keeps them (tests/test_regtest.py)."""
    with open(os.path.join(HERE, version, name)) as f:
        return list(json.load(f))


def refused(f, why):
    try:
        f()
    except WalletError as e:
        assert why in str(e), e
        return
    raise AssertionError(f'not refused: expected "{why}"')


def main():
    tmp = tempfile.mkdtemp(prefix='pqsbw-format-')
    try:
        # 0.8.8, without its words: it is read, shows no vault, and nothing changes on the disk
        d = os.path.join(tmp, 'w')
        shutil.copytree(V088, d)
        w = Wallet(d, None)
        assert (w.network, w.birth, w.issued, w.opened) == ('regtest', 1765, 3, False), (w.network, w.birth, w.issued)
        refused(lambda: w.address(0), 'not open')
        recs = w._records()
        assert sorted(recs) == [0, 1] and recs[0]['recovered_by'] == 'import' and recs[0]['change_vault'] == 1, recs[0]
        assert recs[1]['signed'] and [p['amount'] for p in recs[1]['payments']] == [20_000, 5_000], recs[1]
        assert w.record(1) == recs[1] and w.record(2) is None
        refused(lambda: Wallet(d, None, bip39.new_phrase()), 'not the 12 words of this wallet')
        same(d, V088)
        print('0.8.8 without its words: read, and nothing changes: ok')

        # 0.8.8, with its words: the folder of 0.9.0, byte for byte (seed.json erased, the rest as it was)
        w = Wallet(d, None, WORDS.upper())
        assert w.opened and {i: w.address(i) for i in ADDRESS} == ADDRESS
        same(d, V090)
        assert oct(os.stat(os.path.join(d, 'wallet.json')).st_mode & 0o777) == '0o600'
        print('0.8.8 with its words becomes 0.9.0: ok')

        # a crash between writing wallet.json and erasing seed.json leaves both: the next opening erases seed.json
        d2 = os.path.join(tmp, 'crash')
        shutil.copytree(V090, d2)
        shutil.copy(os.path.join(V088, 'seed.json'), os.path.join(d2, 'seed.json'))
        Wallet(d2, None)
        assert os.path.exists(os.path.join(d2, 'seed.json'))
        Wallet(d2, None, WORDS)
        same(d2, V090)
        print('a migration cut in two: ok')

        # 0.9.0: read with its words, as it was written; other words are refused
        d = os.path.join(tmp, 'v')
        shutil.copytree(V090, d)
        w = Wallet(d, None, WORDS)
        assert (w.network, w.birth, w.issued) == ('regtest', 1765, 3) and {i: w.address(i) for i in ADDRESS} == ADDRESS
        assert w._records() == recs
        refused(lambda: Wallet(d, None, bip39.new_phrase()), 'not the 12 words of this wallet')
        same(d, V090)
        print('0.9.0 read as written: ok')

        # written back: a new folder from what was read, and the same folder written over, give the same bytes
        s, copy = FileStore(d), FileStore(os.path.join(tmp, 'copy'))
        copy.create(s.public(), s.state())
        for i, r in s.records().items():
            copy.add_record(i, r)
        same(copy.path, V090)
        for i, r in s.records().items():
            s.update_record(i, r)
        assert s.update_state(lambda st: st.update(issued=4)) is None and raw(d, 'state.json') == b'{"issued": 4}\n'
        s.update_state(lambda st: st.update(issued=3))
        os.unlink(os.path.join(d, 'state.lock'))        # the lock update_state takes: no data, and not in the example
        same(d, V090)
        for name in files(V090):
            assert oct(os.stat(os.path.join(copy.path, name)).st_mode & 0o777) == '0o600', name
        assert all(oct(os.stat(p).st_mode & 0o777) == '0o700' for p in (copy.path, os.path.join(copy.path, 'vaults')))
        print('written back the same, byte for byte, 600: ok')

        # a record is written once, and so is a wallet: a second one is refused, over 0.9.0 and over 0.8.8 alike
        old = os.path.join(tmp, 'old')
        os.makedirs(os.path.join(old, 'vaults'))
        shutil.copy(os.path.join(V088, 'seed.json'), os.path.join(old, 'seed.json'))
        for f in (lambda: copy.add_record(1, dict(recs[1], txid='00' * 32)), lambda: copy.create(s.public(), s.state()),
                  lambda: FileStore(old).create(s.public(), s.state())):
            try:
                f()
                raise AssertionError('written over')
            except WalletError as e:
                assert 'is already there' in str(e) or 'holds the spends of another wallet' in str(e), e
        same(copy.path, V090)
        assert files(old) == ['seed.json'] and raw(old, 'seed.json') == raw(V088, 'seed.json')
        print('a record, and a wallet, written once: ok')

        # what Wallet.create writes: the keys of 0.9.0 in their order, and a check of the words, never the words
        n = os.path.join(tmp, 'new')
        Wallet.create(n, 'regtest', WORDS, birth=1765)
        made, ex = json.loads(raw(n, 'wallet.json')), json.loads(raw(V090, 'wallet.json'))
        assert list(made) == list(ex) and made['check'] == ex['check'] and made['birth'] == 1765, (made, ex)
        assert files(n) == ['state.json', 'wallet.json'] and all(b'abandon' not in raw(n, f) for f in files(n))
        assert all(b'abandon' not in raw(V090, f) for f in files(V090))
        print('a new wallet keeps a check of its words, not the words: ok')

        # wipe takes every file away, wallet.json last, and leaves the empty folders
        copy.wipe()
        assert os.listdir(copy.path) == ['vaults'] and os.listdir(os.path.join(copy.path, 'vaults')) == []
        print('all passed')
    finally:
        shutil.rmtree(tmp)


if __name__ == '__main__':
    main()
