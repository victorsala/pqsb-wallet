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
import re
import shutil
import tempfile

from pqsbw import bip39
from pqsbw.core import store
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


def only_names(text):
    """Whether every word in text, a file of the wallet, is one of its names or hex: the words of a phrase written in
    it would stand out. Not a search for each word of the phrase: some of the names hold BIP39 words ("check",
    "network" holds "work", "issued" holds "issue"), and so may a hex check ("fee"), which made such a test fail now
    and then."""
    names = {'scheme', 'pqsb', 'wallet', 'v', 'network', 'regtest', 'signet', 'mainnet', 'birth', 'created', 'check',
             'issued', 'adopt', 'true', 'false'}
    return all(w in names or set(w) <= set('abcdef') for w in re.findall(r'[a-z]+', text.lower()))


def write(folder, name, data, indent=1):
    with open(os.path.join(folder, name), 'w') as f:
        f.write(json.dumps(data, indent=indent) + '\n')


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

        # a record or a wallet another process wrote a moment ago, between the look and the write: refused all the same
        # (os.link), the first one kept, no file left behind
        lexists = os.path.lexists
        target = os.path.join(copy.path, 'vaults', '1.json')
        os.path.lexists = lambda p: False if p == target else lexists(p)
        try:
            refused(lambda: copy.add_record(1, dict(recs[1], txid='00' * 32)), 'is already there')
        finally:
            os.path.lexists = lexists
        same(copy.path, V090)
        print('a record written at the same moment by another: refused, the first kept: ok')

        # a migration another process makes at the same moment: the wallet.json it wrote is kept, if of the same words
        for theirs, ok in ((json.loads(raw(V090, 'wallet.json')), True), (dict(json.loads(raw(V090, 'wallet.json')), check='0' * 16), False)):
            r = os.path.join(tmp, 'race')
            shutil.copytree(V088, r)
            write(r, 'wallet.json', theirs)
            try:
                FileStore(r).migrate(json.loads(raw(V090, 'wallet.json')))
                assert ok, 'a wallet.json of other words was taken'
                same(r, V090)
            except WalletError as e:
                assert not ok and 'is already there' in str(e), e
                assert raw(r, 'seed.json') == raw(V088, 'seed.json')
            shutil.rmtree(r)
        print('a migration at the same moment as another: ok')

        # what a migration refuses, touching nothing: a seed.json of other words next to wallet.json (an earlier version
        # put back over a folder migrated already), a wallet.json with no check or a wrong one, a BIP39 passphrase
        def folder(name, src, change):
            f = os.path.join(tmp, name)
            shutil.copytree(src, f)
            change(f)
            return f, {n: raw(f, n) for n in files(f)}
        other = bip39.new_phrase()
        cases = [
            (V090, lambda f: write(f, 'seed.json', dict(json.loads(raw(V088, 'seed.json')), phrase=other)), WORDS, 'holds two wallets'),
            (V090, lambda f: write(f, 'seed.json', dict(json.loads(raw(V088, 'seed.json')), phrase=other)), other, 'not the 12 words'),
            (V090, lambda f: write(f, 'wallet.json', {k: v for k, v in json.loads(raw(V090, 'wallet.json')).items() if k != 'check'}), WORDS, 'not the 12 words'),
            (V090, lambda f: write(f, 'wallet.json', dict(json.loads(raw(V090, 'wallet.json')), check=None)), WORDS, 'not the 12 words'),
            (V088, lambda f: write(f, 'seed.json', dict(json.loads(raw(V088, 'seed.json')), passphrase='x')), WORDS, 'BIP39 passphrase'),
        ]
        for k, (src, change, typed, why) in enumerate(cases):
            f, before = folder(f'refuse{k}', src, change)
            refused(lambda: Wallet(f, None, typed), why)
            assert {n: raw(f, n) for n in files(f)} == before, (k, why)
        print('two wallets in one folder, a broken check, a passphrase: refused, nothing changed: ok')

        # a migration whose wallet.json is there already, of the same words (a crash cut it short): it is kept as it is
        # and seed.json goes; and one cut before wallet.json is written keeps seed.json
        f, _ = folder('kept', V090, lambda f: (write(f, 'wallet.json', json.loads(raw(V090, 'wallet.json')), indent=None),
                                               shutil.copy(os.path.join(V088, 'seed.json'), f)))
        mine = raw(f, 'wallet.json')
        Wallet(f, None, WORDS)
        assert raw(f, 'wallet.json') == mine and not os.path.exists(os.path.join(f, 'seed.json'))
        f, before = folder('cut', V088, lambda f: None)
        link = store.os.link

        def broken(*a):
            raise OSError('cut short')
        store.os.link = broken
        try:
            Wallet(f, None, WORDS)
            raise AssertionError('not cut short')
        except OSError:
            pass
        finally:
            store.os.link = link
        assert {n: raw(f, n) for n in files(f)} == before, files(f)
        print('a migration with wallet.json there already, and one cut before it: ok')

        # a wallet open here, closed meanwhile by another process that made a new one in the folder: it writes nothing
        f, _ = folder('stale', V090, lambda f: None)
        stale = Wallet(f, None, WORDS)
        FileStore(f).wipe()
        Wallet.create(f, 'regtest', other, birth=1)
        before = raw(f, 'state.json')
        refused(stale.issue, 'another took its place')
        assert raw(f, 'state.json') == before and Wallet(f, None, other).issued == 0
        print('a wallet closed and replaced under one open here: ok')

        # what Wallet.create writes: the keys of 0.9.0 in their order, and a check of the words, never the words
        n = os.path.join(tmp, 'new')
        Wallet.create(n, 'regtest', WORDS, birth=1765)
        made, ex = json.loads(raw(n, 'wallet.json')), json.loads(raw(V090, 'wallet.json'))
        assert list(made) == list(ex) and made['check'] == ex['check'] and made['birth'] == 1765, (made, ex)
        assert files(n) == ['state.json', 'wallet.json'] and all(b'abandon' not in raw(n, f) for f in files(n))
        assert all(only_names(raw(n, f).decode()) for f in files(n))
        assert all(b'abandon' not in raw(V090, f) for f in files(V090))
        print('a new wallet keeps a check of its words, not the words: ok')

        # wipe takes every file away, state.json last, and leaves the empty folders
        copy.wipe()
        assert os.listdir(copy.path) == ['vaults'] and os.listdir(os.path.join(copy.path, 'vaults')) == []
        print('all passed')
    finally:
        shutil.rmtree(tmp)


if __name__ == '__main__':
    main()
