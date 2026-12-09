"""Checks of the phrase and of the derivation. Run: python3 -m tests.test_derive (in pqsb-wallet/)."""
import hashlib
import time

from pqsbw import bip39, derive
from qsb2 import p2wsh_tags

ok = True


def check(what, good):
    global ok
    ok &= bool(good)
    print(('  ok    ' if good else '  FAIL  ') + what)


# BIP39's first test vector (entropy of zeros, passphrase TREZOR).
zeros = 'abandon ' * 11 + 'about'
check('the phrase of 128 zero bits', bip39.from_entropy(bytes(16)) == zeros)
check('BIP39 seed of the first test vector', bip39.seed(zeros, 'TREZOR').hex() ==
      'c55257c360c07c72029aebc1b53c05ed0362ada38ead3e3e9efa3708e53495531f09a6987599d18264c1e1c92f2cf141630c7a3c4ab7c81b2f001698e7463b04')
try:
    bip39.check('abandon ' * 12)
    check('a wrong checksum is refused', False)
except ValueError:
    check('a wrong checksum is refused', True)
p = bip39.new_phrase()
check('a new phrase passes its own check', bip39.check(p) == p)
try:                                        # by its place: the word itself is mostly one of yours, mistyped
    bip39.check(' '.join(p.split()[:2] + ['qwerty'] + p.split()[3:]))
    check('a word not in the list is refused by its place, not repeated', False)
except ValueError as e:
    check('a word not in the list is refused by its place, not repeated',
          str(e) == 'word 3 is not in the BIP39 list' and 'qwerty' not in str(e))

seed = bip39.seed(zeros)
t = time.time()
a = derive.vault(seed, 'regtest', 0)
took = time.time() - t
b = derive.vault(seed, 'regtest', 0)
check(f'vault 0 is the same twice (one vault in {took * 1000:.0f} ms)', a.script == b.script and a.s == b.s and a.key == b.key)
check('vault 1 is another vault', derive.vault(seed, 'regtest', 1).script != a.script)
check('the same number on signet is another vault', derive.vault(seed, 'signet', 0).script != a.script)
check('and on mainnet, another again', derive.vault(seed, 'mainnet', 0).script not in (a.script, derive.vault(seed, 'signet', 0).script))
# mainnet is "main" to PQSB's code: its addresses are bc1, and other networks' addresses are refused
from qsb2.tx import script_of_address
from pqsbw.chain import Esplora
from pqsbw.config import qsb2_network
m = derive.vault(seed, 'mainnet', 0)
check('a mainnet vault has a bc1q address', derive.address(m, 'mainnet').startswith('bc1q'))
check('an Esplora server is asked about the same bc1q address',
      Esplora('https://example.invalid', 'mainnet')._address(derive.script_pubkey(m)) == derive.address(m, 'mainnet'))
check('a mainnet address gives its script back', script_of_address(derive.address(m, 'mainnet'), qsb2_network('mainnet')) == derive.script_pubkey(m))
check('the lock file of a mainnet vault says main, for the PQSB tools', p2wsh_tags.to_json(m, qsb2_network('mainnet'))['network'] == 'main')
for other, net in (('tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx', 'a signet address'), ('mipcBbFg9gMiCh81Kj8tqqdgoZub1ZJRfn', 'a testnet P2PKH')):
    try:
        script_of_address(other, qsb2_network('mainnet'))
        check(f'{net} is refused on mainnet', False)
    except ValueError:
        check(f'{net} is refused on mainnet', True)
for good in ('bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4', '1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2', '3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy'):
    try:
        check(f'{good[:6]}… is a mainnet address', len(script_of_address(good, qsb2_network('mainnet'))) in (22, 23, 25))
    except ValueError as x:
        check(f'{good[:6]}… is a mainnet address ({x})', False)
check('another phrase gives another vault', derive.vault(bip39.seed(p), 'regtest', 0).script != a.script)
limits, n, sched, sizes, cap = p2wsh_tags.LEVELS[80]
check(f'the lock is level 80 with tags: {n} commitments, limits {list(limits)}', a.D == tuple(limits) and a.n == n and a.sched == sched)
d = p2wsh_tags.to_json(a, 'regtest')
check('the lock file rebuilds from its secrets (from_json checks the script)', p2wsh_tags.from_json(d).script == a.script)
# The frozen vectors (docs/DERIVATION.md): if one fails, the derivation changed, here or in the PQSB code it uses, and
# every wallet of version 1 would find other vaults. Never update them to make the test pass.
import json, os
vectors = json.load(open(os.path.join(os.path.dirname(__file__), 'vectors.json')))
for v in vectors:
    sd = bip39.seed(zeros, v['passphrase'])
    lock = derive.vault(sd, v['network'], v['index'])
    got = dict(v, vault_key=derive.vault_key(sd, v['network'], v['index']).hex(), address=derive.address(lock, v['network']),
               script_bytes=len(lock.script), script_sha256=hashlib.sha256(lock.script).hexdigest())
    check(f"vector: {v['network']} vault {v['index']}, passphrase {v['passphrase'] or '(none)'}", got == v)
print(f'  vault 0 of the test phrase: {derive.address(a, "regtest")}, script {len(a.script):,} bytes, '
      f'sha256 {hashlib.sha256(a.script).hexdigest()[:16]}...')
print('all passed' if ok else 'SOME FAILED')
raise SystemExit(0 if ok else 1)
