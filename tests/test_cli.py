"""The command line as a person runs it, python3 -m pqsbw, against the regtest node of tools/regtest.sh:
python3 -m tests.test_cli

The words are kept nowhere, so every command that needs a vault reads them: here through a pipe, as a script would
(at a terminal it asks for them without showing them). New words in a temporary folder each run; the live wallets are
not touched."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

from pqsbw import bip39
from pqsbw.config import Config
from pqsbw.wallet import Wallet
from tests.test_format import only_names
from tests.test_regtest import faucet, fund, mine, node

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def pqsbw(d, *args, words=None, env=None):
    """python3 -m pqsbw on the regtest wallet of folder d; words: the first line of its input (none: an empty input);
    env: more environment. (exit code, output, errors)."""
    r = subprocess.run([sys.executable, '-m', 'pqsbw', '--network', 'regtest', '--datadir', d, *args],
                       input='' if words is None else words + '\n', capture_output=True, text=True, cwd=ROOT,
                       timeout=900, env=dict(os.environ, **(env or {})))
    return r.returncode, r.stdout, r.stderr


def failed(result, why):
    code, out, err = result
    assert code != 0 and why in err, (code, out, err)
    return err


def main():
    tmp = tempfile.mkdtemp(prefix='pqsbw-cli-')
    try:
        d = os.path.join(tmp, 'a')
        phrase = bip39.new_phrase()
        tip = node.tip()

        # init --restore: the words from the input, kept nowhere; the chain read from the node named, in config.json
        code, out, err = pqsbw(d, 'init', '--restore', '--rpc', node.url, '--cookie', node.cookie, '--birth', str(tip),
                               words=phrase)
        assert code == 0 and 'wallet made in' in out and 'the words are not kept' in err, (code, out, err)
        assert sorted(os.listdir(d)) == ['config.json', 'state.json', 'vaults', 'wallet.json'], os.listdir(d)
        assert phrase not in open(os.path.join(d, 'wallet.json')).read()
        assert all(only_names(open(os.path.join(d, n)).read()) for n in ('state.json', 'wallet.json'))
        w = Wallet(d, node, phrase)
        print('init --restore: ok')

        # what needs a vault reads the words: the right ones work, any others are refused, and none is no answer
        code, out, err = pqsbw(d, 'receive', words=phrase.upper())
        assert code == 0 and out.strip() == f'vault 0: {w.address(0)}', (code, out, err)
        failed(pqsbw(d, 'receive', words=bip39.new_phrase()), 'not the 12 words of this wallet')
        failed(pqsbw(d, 'receive'), 'a phrase has 12 words')
        bad = phrase.split()
        bad[4] = 'qwerty'
        err = failed(pqsbw(d, 'scan', words=' '.join(bad)), 'word 5 is not in the BIP39 list')
        assert 'qwerty' not in err, err
        failed(pqsbw(d, 'show', '0', words=bip39.new_phrase()), 'not the 12 words')
        print('the words read from the input, and refused if they are not these: ok')

        # a spend: paid, signed with the words (--yes: no question), then its hex and its sending with no words at all
        fund(w.address(0), 60_000)
        mine()
        code, out, err = pqsbw(d, 'scan', words=phrase)
        assert code == 0 and 'protected' in out and '60.000' in out, (code, out, err)
        to = faucet('getnewaddress')
        failed(pqsbw(d, 'hex', '0'), 'has no signed spend')
        send = ('send', '0', to, '20000', '--fee-rate', '2', '--yes', '--high-fee-ok')
        issued = json.load(open(os.path.join(d, 'state.json')))['issued']
        failed(pqsbw(d, *send, words=phrase, env={'PQSBW_JOBS': os.path.join(tmp, 'nowhere')}), 'is not there')
        failed(pqsbw(d, 'hex', '0'), 'has no signed spend')                  # nothing signed, no change vault taken
        assert json.load(open(os.path.join(d, 'state.json')))['issued'] == issued
        mem = tempfile.mkdtemp(dir=tmp)                  # PQSBW_JOBS: the solver's job files there, in memory say
        code, out, err = pqsbw(d, *send, words=phrase, env={'PQSBW_JOBS': mem})
        assert code == 0 and 'signed ' in out and 'written to vaults/0.json' in out, (code, out, err)
        own = os.listdir(mem)
        assert len(own) == 1 and own[0].startswith(os.path.basename(d) + '-') and not os.listdir(os.path.join(mem, own[0]))
        rec = Wallet(d, node).record(0)
        assert rec and rec['amount'] == 20_000 and not rec['broadcast'], rec
        code, out, err = pqsbw(d, 'hex', '0')
        assert code == 0 and out.strip() == rec['hex'], (code, out, err)
        code, out, err = pqsbw(d, 'broadcast', '0')
        assert code == 0 and rec['txid'] in out, (code, out, err)
        mine()
        code, out, err = pqsbw(d, 'show', '0', words=phrase)
        assert code == 0 and 'spent' in out and rec['txid'] in out, (code, out, err)
        failed(pqsbw(d, 'send', '0', to, '1000', '--yes', words=phrase), 'signed already')     # once, ever
        print('a spend signed with the words, its hex and its sending without them: ok')

        # lock-json: a vault as PQSB's lock.json, written 600, only with the words
        out_file = os.path.join(tmp, 'lock.json')
        failed(pqsbw(d, 'lock-json', '1', out_file, words=bip39.new_phrase()), 'not the 12 words')
        assert not os.path.exists(out_file)
        code, out, err = pqsbw(d, 'lock-json', '1', out_file, words=phrase)
        assert code == 0 and oct(os.stat(out_file).st_mode & 0o777) == '0o600', (code, out, err)
        os.unlink(out_file)
        print('lock-json: ok')

        # init with new words: printed once, kept nowhere
        n = os.path.join(tmp, 'new')
        code, out, err = pqsbw(n, 'init', '--birth', '0')
        assert code == 0 and 'the 12 words (a test network):' in out, (code, out, err)
        printed = out.split('the 12 words (a test network):')[1].strip()
        assert bip39.check(printed) == printed and printed not in open(os.path.join(n, 'wallet.json')).read()
        assert Wallet(n, node, printed).opened
        print('init with new words: ok')

        # a folder of 0.8.9, whose words were in seed.json: the first command with the right words erases it
        o = os.path.join(tmp, 'old')
        os.makedirs(os.path.join(o, 'vaults'), mode=0o700)
        po = bip39.new_phrase()
        with open(os.path.join(o, 'seed.json'), 'w') as f:
            f.write(json.dumps(dict(scheme='pqsb-wallet/v1', network='regtest', phrase=po, birth=tip, created=1), indent=1) + '\n')
        shutil.copy(os.path.join(d, 'config.json'), o)
        failed(pqsbw(o, 'receive', words=phrase), 'not the 12 words')
        assert os.path.exists(os.path.join(o, 'seed.json'))
        code, out, err = pqsbw(o, 'receive', words=po)
        assert code == 0 and out.startswith('vault 0: bcrt1'), (code, out, err)
        assert os.path.exists(os.path.join(o, 'wallet.json')) and not os.path.exists(os.path.join(o, 'seed.json')), os.listdir(o)
        print('a folder of 0.8.9 migrated from the command line: ok')

        # jobs, the folder for the solver's job files: from the config file, and PQSBW_JOBS over it
        conf = os.path.join(tmp, 'config.toml')
        open(conf, 'w').write('jobs = "~/mem"\n')
        before = dict(os.environ)
        try:
            os.environ.update(PQSBW_CONFIG=conf, HOME=tmp)
            os.environ.pop('PQSBW_JOBS', None)
            assert Config('regtest').jobs == os.path.join(tmp, 'mem')
            os.environ['PQSBW_JOBS'] = '/run/elsewhere'
            assert Config('regtest').jobs == '/run/elsewhere'
            os.environ.pop('PQSBW_JOBS')
            open(conf, 'w').write('')
            assert Config('regtest').jobs is None
        finally:
            os.environ.clear()
            os.environ.update(before)
        print('jobs in the config: ok')
        print('all passed')
    finally:
        shutil.rmtree(tmp)


if __name__ == '__main__':
    main()
