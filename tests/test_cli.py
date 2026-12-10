"""The command line as a person runs it, python3 -m pqsbw, against the regtest node of tools/regtest.sh:
python3 -m tests.test_cli

Nothing of a wallet is kept, so every command that needs a vault reads the words: here through a pipe, as a script
would (at a terminal it asks for them without showing them). New words each run, a temporary folder for the chain
server and the job files; the live wallets are not touched."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

from pqsbw import bip39
from pqsbw.config import Config
from pqsbw.core.store import write_private
from pqsbw.wallet import Wallet, fingerprint
from tests.test_regtest import faucet, fund, mine, node

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def pqsbw(d, *args, words=None, env=None):
    """python3 -m pqsbw on regtest, with folder d; words: the first line of its input (none: an empty input);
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
        d = os.path.join(tmp, 'a')          # the network's folder: the chain server, as Preferences writes it
        os.makedirs(d, mode=0o700)
        write_private(os.path.join(d, 'config.json'), json.dumps({'chain': 'bitcoind', 'rpc': node.url,
                                                                  'cookie': node.cookie}) + '\n')
        phrase = bip39.new_phrase()
        w = Wallet('regtest', node, phrase)

        # new: 12 words and the block their wallet starts at, printed once, kept nowhere
        code, out, err = pqsbw(d, 'new')
        assert code == 0 and 'the 12 words (a test network):' in out and 'nothing is kept' in err, (code, out, err)
        printed = out.split('the 12 words (a test network):')[1].split('\n')[0].strip()
        assert bip39.check(printed) == printed and f'its first block: {node.tip()}' in out, out
        assert f'its fingerprint: {fingerprint(bip39.seed(printed))}' in out, out
        assert os.listdir(d) == ['config.json']
        for gone in ('init', 'hex', 'broadcast'):
            failed(pqsbw(d, gone, '0'), 'invalid choice')
        print('new: ok')

        # what needs a vault reads the words: any 12 words open their wallet, from the chain; none, or not 12 words of
        # BIP39, is no answer
        code, out, err = pqsbw(d, 'receive', words=phrase.upper())
        assert code == 0 and out.strip() == f'vault 0: {w.address(0)}', (code, out, err)
        assert f'wallet {w.fingerprint}: ' in err, err          # every command names the wallet it opened
        code, out, err = pqsbw(d, 'receive', '--count', '3', words=phrase)      # one command: each a new one
        assert code == 0 and out.split('\n')[:3] == [f'vault {k}: {w.address(k)}' for k in range(3)], (code, out, err)
        failed(pqsbw(d, 'receive'), 'a phrase has 12 words')
        bad = phrase.split()
        bad[4] = 'qwerty'
        err = failed(pqsbw(d, 'scan', words=' '.join(bad)), 'word 5 is not in the BIP39 list')
        assert 'qwerty' not in err, err
        assert os.listdir(d) == ['config.json']
        print('the words read from the input, and nothing kept: ok')

        # receive gives the first vault that never got anything, the same until it is paid
        fund(w.address(0), 60_000)
        fund(w.address(1), 30_000)
        mine()
        code, out, err = pqsbw(d, 'scan', words=phrase)
        assert code == 0 and 'protected' in out and '60.000' in out, (code, out, err)
        for _ in range(2):
            code, out, err = pqsbw(d, 'receive', words=phrase)
            assert code == 0 and out.strip() == f'vault 2: {w.address(2)}', (code, out, err)
        print('receive: the first vault never paid: ok')

        # a spend: signed with the words and sent at once, since nothing is kept for later; none with a folder of
        # jobs that is not there
        to = faucet('getnewaddress')
        send = ('send', '0', to, '20000', '--fee-rate', '2', '--yes', '--high-fee-ok')
        failed(pqsbw(d, *send, words=phrase, env={'PQSBW_JOBS': os.path.join(tmp, 'nowhere')}), 'is not there')
        assert w.vault(0)['status'] == 'protected'
        mem = tempfile.mkdtemp(dir=tmp)                  # PQSBW_JOBS: the solver's job files there, in memory say
        code, out, err = pqsbw(d, *send, words=phrase, env={'PQSBW_JOBS': mem})
        assert code == 0 and 'signed ' in out and 'broadcast ' in out, (code, out, err)
        txid = out.split('broadcast ')[1].split()[0]
        assert os.listdir(mem) == [] and os.listdir(d) == ['config.json'], os.listdir(d)     # and no wallet in d
        mine()
        code, out, err = pqsbw(d, 'show', '0', words=phrase)
        assert code == 0 and 'spent' in out and txid in out, (code, out, err)
        failed(pqsbw(d, 'send', '0', to, '1000', '--yes', words=phrase), 'signed already')     # read from the chain
        # --no-send: its hex, sent nowhere
        code, out, err = pqsbw(d, 'send', '1', to, 'all', '--fee-rate', '2', '--yes', '--high-fee-ok', '--no-send',
                               words=phrase)
        raw = out.strip().split('\n')[-1]
        assert code == 0 and 'not sent' in err and 'broadcast' not in out, (code, out, err)
        assert node.call('decoderawtransaction', raw)['txid'] == out.split('signed ')[1].split(':')[0]
        assert w.vault(1)['status'] == 'protected'
        node.broadcast(raw)
        mine()
        assert w.vault(1)['status'] == 'elsewhere'          # this copy has no record of it: another one sent it
        print('a spend signed and sent at once, or printed: ok')

        # lock-json: a vault as PQSB's lock.json, written 600
        out_file = os.path.join(tmp, 'lock.json')
        code, out, err = pqsbw(d, 'lock-json', '1', out_file, words=phrase)
        assert code == 0 and oct(os.stat(out_file).st_mode & 0o777) == '0o600', (code, out, err)
        os.unlink(out_file)
        print('lock-json: ok')

        # the folder of a wallet of 0.9.2 or before: not read, not touched
        o = os.path.join(tmp, 'old')
        os.makedirs(os.path.join(o, 'vaults'), mode=0o700)
        shutil.copy(os.path.join(d, 'config.json'), o)
        olds = {'wallet.json': '{"check": "00"}\n', 'seed.json': '{"phrase": "x"}\n', 'state.json': '{"issued": 7}\n'}
        for n, text in olds.items():
            open(os.path.join(o, n), 'w').write(text)
        code, out, err = pqsbw(o, 'receive', words=bip39.new_phrase())
        assert code == 0 and out.startswith('vault 0: bcrt1'), (code, out, err)
        assert all(open(os.path.join(o, n)).read() == text for n, text in olds.items())
        print('an old wallet folder, untouched: ok')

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

        # doctor: what the wallet needs, with no words; and nothing runs on a PQSB that is not the one it was checked
        # with, unless asked to
        from pqsbw import PQSB_APP
        code, out, err = pqsbw(d, 'doctor')
        assert code == 0 and 'BAD' not in out and all(f'ok   {k}: ' in out for k in ('qsb2', 'solver', 'verifier', 'job files', 'chain')), (code, out, err)
        other = os.path.join(tmp, 'pqsb')
        shutil.copytree(os.path.join(PQSB_APP, 'qsb2'), os.path.join(other, 'qsb2'), ignore=shutil.ignore_patterns('__pycache__'))
        open(os.path.join(other, 'qsb2', 'tx.py'), 'a').write('\n# changed\n')
        failed(pqsbw(d, 'receive', words=phrase, env={'PQSB_APP': other}), 'is not the one this version was checked with (qsb2/tx.py')
        code, out, err = pqsbw(d, 'doctor', env={'PQSB_APP': other})
        assert code != 0 and 'BAD  qsb2: qsb2/tx.py is not the one of PQSB 3580b12' in out, (code, out, err)
        code, out, err = pqsbw(d, 'receive', words=phrase, env={'PQSB_APP': other, 'PQSBW_QSB2_ANY': '1'})
        assert code == 0 and out.startswith('vault '), (code, out, err)
        print('doctor, and a changed PQSB refused: ok')
        print('all passed')
    finally:
        shutil.rmtree(tmp)


if __name__ == '__main__':
    main()
