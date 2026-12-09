"""The files of a wallet folder, fixed: python3 -m tests.test_format

tests/wallet_format is a regtest wallet that 0.8.8 wrote: BIP39's public test words, worth nothing, and never to be
paid (the same words in a wallet that reads a chain would spend its vaults). Its vaults/0.json is a spend adopted
after an import, vaults/1.json one signed there, to two addresses. This code must read the folder as it is, and write
each file back the same, byte for byte. No node: only the files, and PQSB for the addresses."""
import json
import os
import shutil
import tempfile

from pqsbw.core.store import FileStore
from pqsbw.wallet import Wallet, WalletError

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'wallet_format')
FILES = ['seed.json', 'state.json', 'vaults/0.json', 'vaults/1.json']
WORDS = ' '.join(['abandon'] * 11 + ['about'])
ADDRESS = {0: 'bcrt1q8x9g6m5kx70ajgl6jpfsdspvu90gf66kq5uv406qxlfktw3yneysh96x5d',
           1: 'bcrt1q2p6udt67dwxq6m6jpspm3lx4743lurynh5h9psa5wq6vcnman74s80fzq2'}


def raw(folder, name):
    with open(os.path.join(folder, name), 'rb') as f:
        return f.read()


def same(folder):
    for name in FILES:
        assert raw(folder, name) == raw(HERE, name), f'{name} is not written as before'


def keys(name):
    """The keys of a file of the example, in their order: what the wallet writes keeps them (tests/test_regtest.py)."""
    with open(os.path.join(HERE, name)) as f:
        return list(json.load(f))


def main():
    tmp = tempfile.mkdtemp(prefix='pqsbw-format-')
    try:
        d = os.path.join(tmp, 'w')
        shutil.copytree(HERE, d)

        # read: the wallet opens as it was written
        w = Wallet(d, None)
        assert (w.network, w.birth, w.issued, w.phrase()) == ('regtest', 1765, 3, WORDS), (w.network, w.birth, w.issued)
        assert {i: w.address(i) for i in ADDRESS} == ADDRESS
        recs = w._records()
        assert sorted(recs) == [0, 1] and recs[0]['recovered_by'] == 'import' and recs[0]['change_vault'] == 1, recs[0]
        assert recs[1]['signed'] and [p['amount'] for p in recs[1]['payments']] == [20_000, 5_000], recs[1]
        assert w.record(1) == recs[1] and w.record(2) is None
        print('read as written: ok')

        # written back: a new folder from what was read, and the same folder written over, give the same bytes
        s, copy = FileStore(d), FileStore(os.path.join(tmp, 'copy'))
        copy.create(s.seed(), s.state())
        for i, r in s.records().items():
            copy.add_record(i, r)
        same(copy.path)
        for i, r in s.records().items():
            s.update_record(i, r)
        assert s.update_state(lambda st: st.update(issued=4)) is None and raw(d, 'state.json') == b'{"issued": 4}\n'
        s.update_state(lambda st: st.update(issued=3))
        same(d)
        for name in FILES:
            assert oct(os.stat(os.path.join(copy.path, name)).st_mode & 0o777) == '0o600', name
        assert all(oct(os.stat(p).st_mode & 0o777) == '0o700' for p in (copy.path, os.path.join(copy.path, 'vaults')))
        print('written back the same, byte for byte, 600: ok')

        # a record is written once: a second one for the same vault is refused, and the first stays
        for f in (lambda: copy.add_record(1, dict(recs[1], txid='00' * 32)), lambda: copy.create(s.seed(), s.state())):
            try:
                f()
                raise AssertionError('written over')
            except WalletError as e:
                assert 'is already there' in str(e) or 'holds the spends of another wallet' in str(e), e
        same(copy.path)
        print('a record, and the words, written once: ok')

        # wipe takes every file away, the words last, and leaves the empty folders
        copy.wipe()
        assert os.listdir(copy.path) == ['vaults'] and os.listdir(os.path.join(copy.path, 'vaults')) == []
        print('all passed')
    finally:
        shutil.rmtree(tmp)


if __name__ == '__main__':
    main()
