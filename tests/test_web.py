"""The web page with no wallet, a new one, opening it with its words in one browser and not another, locking it, the
three words asked back and how many wrong ones it takes, taking it off and importing its words, the history, the
preferences (language, unit, network, chain server), logging out, the form token and the origin, and a wallet of 0.8.9
whose words leave the disk, against the regtest node of tools/regtest.sh: python3 -m tests.test_web

A server on a free port and a temporary folder each run; the live wallets are not touched."""
import fcntl
import gc
import html
import http.client
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import weakref
from http.server import ThreadingHTTPServer

from pqsbw import bip39, web
from pqsbw.chain import Esplora
from pqsbw.wallet import GAP, Wallet, WalletError
from tests.test_format import only_names
from tests.test_regtest import faucet, fund, mine, node


class Client:
    """A browser: it opens the page with the address of web-url.txt, and keeps the session cookie that gives."""
    def __init__(self, site):
        self.site = site
        self.extra = ''                     # more cookies: the preferences
        self.set = []                       # the cookies of the last answer
        self.host = site.hosts[0]
        self.sid = ''
        self.enter()

    def enter(self):
        host, token = web.read_url(self.site.url_file)
        assert host == self.site.hosts[0], host
        code, where, _ = self.go('GET', f'/?t={token}', token=False)
        got = [x for x in self.set if x.startswith(f'{self.site.cookie()}=')]
        assert (code, where) == (303, '/') and len(got) == 1 and 'HttpOnly; SameSite=Strict' in got[0], (code, where, self.set)
        self.sid = got[0].split(';')[0].split('=', 1)[1]
        return token

    def go(self, method, path, form=None, token=True, origin=None):
        port = self.site.port
        c = http.client.HTTPConnection('127.0.0.1', port, timeout=900)
        h = {'Host': self.host, 'Cookie': (f'{self.site.cookie()}={self.sid}' if token else 'x=1') + self.extra}
        body = None
        if form is not None:                # the network of the page the form is on, as _csrf writes it
            net = re.search(r'pqsbw_net=(\w+)', self.extra)
            net = self.site.apps[net.group(1) if net and net.group(1) in self.site.apps else self.site.default].network
            body = urllib.parse.urlencode({'csrf': self.site.csrf, 'page_net': net, **form})
            h.update({'Content-Type': 'application/x-www-form-urlencoded', 'Origin': origin or f'http://{self.host}'})
        c.request(method, path, body, h)
        r = c.getresponse()
        self.set = r.msg.get_all('Set-Cookie') or []
        self.headers = r.msg
        out = r.status, r.getheader('Location'), r.read().decode()
        c.close()
        return out

    def get(self, path):
        return self.go('GET', path)

    def post(self, path, form):
        return self.go('POST', path, form)


class Syncing:
    """The regtest node, saying it is (or is not) still catching up."""
    def __init__(self, node, ibd):
        self.node, self.ibd = node, ibd

    def syncing(self):
        return (self.node.tip(), self.node.tip() + 1000) if self.ibd else None

    def __getattr__(self, name):
        return getattr(self.node, name)


def typed(phrase, which, wrong=False):
    words = phrase.split()
    return {f'p{k}': ('zoo' if wrong and words[k] != 'zoo' else 'abandon') if wrong else words[k].upper() for k in which}


def files(d):
    return sorted(os.listdir(d)), sorted(os.listdir(os.path.join(d, 'vaults'))) if os.path.isdir(os.path.join(d, 'vaults')) else None


def main():
    tmp = tempfile.mkdtemp(prefix='pqsbw-web-')
    d = os.path.join(tmp, 'regtest')
    httpd = None
    try:
        os.makedirs(d, mode=0o700)
        app = web.App(d, 'regtest', node, default=lambda: node)
        site = web.Site([app], 0, url_file=os.path.join(tmp, 'web-url.txt'))
        web.Handler.site = site
        httpd = ThreadingHTTPServer(('127.0.0.1', 0), web.Handler)
        site.port = httpd.server_address[1]
        site.new_url()
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        assert site.hosts == [f'pqsbw.localhost:{site.port}'] and web.read_url(site.url_file)[0] == site.hosts[0]
        c = Client(site)

        def ses(cl=None):
            return site.sessions[(cl or c).sid]

        def W(net='regtest', cl=None):
            """The wallet this browser opened on net with its words, or None."""
            got = ses(cl).wallets.get(net)
            return got[0] if got else None

        # no wallet: the welcome page, and every other page sends there
        code, _, body = c.get('/')
        assert code == 200 and 'New wallet' in body and 'Import words' in body and 'href="/close"' not in body, body
        assert '<html lang="en">' in body and 'href="/preferences"' in body, body
        body = c.get('/preferences')[2]
        assert 'name="lang" value="ca"' in body and 'href="/close"' not in body and 'offers only regtest' in body, body
        assert c.get('/vaults')[:2] == (303, '/') and c.get('/close')[:2] == (303, '/')
        assert c.post('/rescan', {})[:2] == (303, '/')
        real = app.node                     # a signet node still catching up: the page says so
        app.network, app.node = 'signet', Syncing(real, True)
        assert 'still syncing: block' in c.get('/')[2]
        app.node = Syncing(real, False)
        assert 'still syncing' not in c.get('/')[2]
        app.network, app.node = 'regtest', real
        print('no wallet: ok')

        # a new wallet: the words, then three of them typed back. Each browser has its own new words
        code, _, body = c.get('/new')
        phrase, which, _ = ses().pending['regtest']
        assert code == 200 and all(f'</span>{w}</li>' in body for w in phrase.split()), body
        nc = Client(site)
        code, _, body = nc.get('/new')
        assert code == 200 and ses(nc).pending['regtest'][0] != phrase and phrase not in html.unescape(body), body
        code, _, body = c.get('/new?step=2')
        assert code == 200 and 'class="words"' not in body and all(f'name="p{k}"' in body for k in which), body
        code, _, body = c.post('/new', typed(phrase, which, wrong=True))
        assert code == 200 and 'not the right one' in body and not os.path.exists(os.path.join(d, 'wallet.json')), body
        code, where, _ = c.post('/new', typed(phrase, which))
        assert (code, where) == (303, '/?done=new'), (code, where)
        assert oct(os.stat(os.path.join(d, 'wallet.json')).st_mode & 0o777) == '0o600'
        assert W() and W().check_words(dict(enumerate(phrase.split()))) and W().birth == node.tip()
        assert 'regtest' not in ses().pending and 'regtest' not in ses(nc).pending          # the other's too
        assert not os.path.exists(os.path.join(d, 'seed.json'))
        assert files(d) == (['state.json', 'vaults', 'wallet.json'], []), files(d)
        assert all(only_names(open(os.path.join(d, n)).read()) for n in ('state.json', 'wallet.json'))
        ses(nc).pending['regtest'] = (bip39.new_phrase(), [0, 1, 2], 0)        # one started long ago: it goes
        site.sweep()
        assert 'regtest' not in ses(nc).pending
        code, _, body = c.get('/?done=new')
        assert code == 200 and 'Wallet created' in body and 'Confirmed balance' in body and 'href="/close"' not in body, body
        assert 'formaction="/lock"' in body, body
        assert 'href="/close"' in c.get('/preferences')[2]
        assert c.get('/new')[:2] == (303, '/') and c.get('/import')[:2] == (303, '/')
        print('new wallet: ok')

        # the words are on no disk, and only the browser that typed them has the wallet open: another types them too
        other = Client(site)
        code, _, body = other.get('/')
        assert code == 200 and 'Open the wallet' in body and 'Confirmed balance' not in body, body
        assert 'action="/words"' not in body and 'earlier version' not in body and 'class="back"' not in body, body
        assert other.get('/vaults')[:2] == (303, '/') and other.get('/close')[:2] == (303, '/')
        assert other.post('/rescan', {})[:2] == (303, '/') and other.post('/receive/new', {})[:2] == (303, '/')
        assert other.post('/words', {})[:2] == (303, '/') and other.post('/close', {})[:2] == (303, '/')
        body = other.get('/preferences')[2]
        assert 'href="/close"' not in body and 'action="/lock"' not in body and 'made on demand · a wallet' in body, body
        assert 'open the wallet with its 12 words first' in body and 'action="/preferences/chain"' not in body, body
        code, where, _ = other.post('/preferences/chain', {'chain': 'esplora', 'esplora': 'http://127.0.0.1:9', 'esplora_mine': 'yes'})
        assert (code, where) == (303, '/') and app.node is node and not os.path.exists(os.path.join(d, 'config.json')), (code, where)
        code, _, body = other.post('/open', {'words': bip39.new_phrase()})
        assert code == 200 and 'not the 12 words of this wallet' in body and W(cl=other) is None, body
        code, _, body = other.post('/open', {'words': 'one two three'})
        assert code == 200 and 'write the 12 words' in body and W(cl=other) is None, body
        code, where, _ = other.post('/open', {'words': ' ' + phrase.upper().replace(' ', '\n')})
        assert (code, where) == (303, '/') and W(cl=other).opened and W(cl=other) is not W(), (code, where)
        assert 'Confirmed balance' in other.get('/')[2] and 'action="/lock"' in other.get('/preferences')[2]
        # Lock: this browser drops them, and the three words it asked; the other keeps its own. Nothing keeps the
        # wallet once dropped (App.wallets holds it weakly)
        assert 'name="p' in other.get('/close')[2] and ('close', 'regtest') in ses(other).ask
        gone = weakref.ref(W(cl=other))
        code, where, _ = other.post('/lock', {})
        assert (code, where) == (303, '/?done=locked') and W(cl=other) is None and W() is not None, (code, where)
        assert ('close', 'regtest') not in ses(other).ask
        assert 'Wallet locked: this browser no longer uses its words.' in other.get('/?done=locked')[2]
        gc.collect()
        assert gone() is None and W() in app.wallets, list(app.wallets)
        # using it keeps it open WORDS_IDLE more, but WORDS_MOST at most from when the words were typed
        assert other.post('/open', {'words': phrase})[0] == 303
        ses(other).wallets['regtest'][1] -= web.WORDS_IDLE - 60
        assert 'Confirmed balance' in other.get('/')[2] and web._clock() - ses(other).wallets['regtest'][1] < 60
        ses(other).wallets['regtest'][2] -= web.WORDS_MOST + 1
        assert 'Open the wallet' in other.get('/')[2] and W(cl=other) is None
        # unused for WORDS_IDLE, an open wallet forgets its words: at the next request, or with none (the server's sweep)
        assert other.post('/open', {'words': phrase})[0] == 303
        ses(other).wallets['regtest'][1] -= web.WORDS_IDLE + 1
        assert 'Open the wallet' in other.get('/')[2] and W(cl=other) is None
        assert other.post('/open', {'words': phrase})[0] == 303
        ses(other).wallets['regtest'][1] -= web.WORDS_IDLE + 1
        sv = web.Server(('127.0.0.1', 0), web.Handler)      # what the server does between requests, with none
        sv.site = site
        try:
            sv.service_actions()
        finally:
            sv.server_close()
        assert W(cl=other) is None and W() is not None and ses(other)
        # three words typed wrong MISSES times in a row: this browser drops the wallet, and asks for the 12 again
        assert other.post('/open', {'words': phrase})[0] == 303
        other.get('/close')
        asked = ses(other).ask[('close', 'regtest')]
        for k in range(web.MISSES - 1):
            code, _, body = other.post('/close', typed(phrase, asked, wrong=True))
            assert code == 200 and 'nothing was erased' in body and ses(other).misses['regtest'] == k + 1, (k, body)
        code, where, _ = other.post('/close', typed(phrase, asked, wrong=True))
        assert (code, where) == (303, '/?done=dropped') and W(cl=other) is None and W() is not None, (code, where)
        body = other.get('/?done=dropped')[2]
        assert f'Words typed wrong {web.MISSES} times in a row' in body and 'action="/open"' in body, body
        assert other.post('/close', typed(phrase, asked))[:2] == (303, '/') and os.path.exists(os.path.join(d, 'wallet.json'))
        assert other.post('/open', {'words': phrase})[0] == 303     # left open here: Close takes it from every browser
        print('the words on no disk, the wallet open in one browser only, Lock, forgotten when unused: ok')

        # every form says the network of its page: one sent from a page of another network does nothing
        assert 'name="page_net" value="regtest"' in c.get('/preferences')[2]
        code, _, body = c.post('/receive/new', {'page_net': 'signet'})     # a network this page does not offer
        assert code == 400 and 'That page was of another network' in body and 'nothing was done' in body, body
        assert W().issued == 0
        assert c.post('/rescan', {'page_net': ''})[0] == 400 and W().issued == 0
        print('the network of each form: ok')

        # every form carries the form token, and comes from the page's own origin: anything else does nothing
        for form, origin in (({'csrf': '0' * 64}, None), ({'csrf': ''}, None), ({}, f'http://pqsbw.localhost:{site.port + 1}'),
                             ({}, 'http://example.com')):
            code, _, body = c.go('POST', '/receive/new', form, origin=origin)
            assert code == 403 and W().issued == 0, (form, origin, code, body)
            assert c.go('POST', '/lock', form, origin=origin)[0] == 403 and W() is not None
        assert c.go('POST', '/receive/new', {}, origin=f'http://{c.host}')[0] == 303 and W().issued == 1
        W().store.update_state(lambda st: st.update(issued=0))
        W().last = None
        print('the form token and the origin: ok')

        # Receive only shows: with no free address it offers to give one, and hands out nothing by itself (a browser
        # that loads links ahead must not use up addresses)
        body = c.get('/receive')[2]
        assert 'No address given yet. Ask for one.' in body and 'action="/receive/new"' in body and W().issued == 0, body
        assert c.headers['Cross-Origin-Opener-Policy'] == 'same-origin' == c.headers['Cross-Origin-Resource-Policy']
        try:                                    # the page listens on this machine only, unless told on purpose
            web.serve([], 0, os.path.join(tmp, 'url.txt'), listen='0.0.0.0')
        except SystemExit as x:
            assert 'PQSBW_ALLOW_REMOTE' in str(x), x
        else:
            raise AssertionError('listening on 0.0.0.0 was not refused')
        try:                                    # IPv4 only: an IPv6 address says so, not a crash
            web.serve([], 0, os.path.join(tmp, 'url.txt'), listen='::1')
        except SystemExit as x:
            assert 'IPv4 only' in str(x), x
        else:
            raise AssertionError('listening on ::1 was taken')
        # a connection that stays silent is closed after Handler.timeout, and a form that never arrives whole too; neither
        # leaves a traceback in the log
        assert 0 < web.Handler.timeout <= 120
        was, web.Handler.timeout = web.Handler.timeout, 1
        err, sys.stderr = sys.stderr, io.StringIO()
        try:
            for head in ('', f'POST /rescan HTTP/1.1\r\nHost: {c.host}\r\nCookie: {site.cookie()}={c.sid}\r\n'
                             f'Content-Length: 10\r\n\r\n'):
                s = socket.create_connection(('127.0.0.1', site.port), timeout=10)
                s.sendall(head.encode())
                assert s.recv(100) == b'', 'a silent connection was answered, or stayed open'
                s.close()
            log = sys.stderr.getvalue()
        finally:
            sys.stderr, web.Handler.timeout = err, was
        assert 'Traceback' not in log, log
        k = http.client.HTTPConnection('127.0.0.1', site.port, timeout=10)    # a length that is no length: refused
        k.putrequest('POST', '/rescan', skip_host=True)
        for name, value in (('Host', c.host), ('Cookie', f'{site.cookie()}={c.sid}'),
                            ('Content-Length', '-1')):
            k.putheader(name, value)
        k.endheaders()
        assert k.getresponse().status == 400
        k.close()
        print('receive only shows, two more headers, no listening on the network, silent connections closed, no negative length: ok')

        # some coins, and a spend signed but not sent: the wallet cannot be taken off
        a0 = W().address(0)
        assert c.post('/receive/new', {})[:2] == (303, '/receive') and a0 in c.get('/receive')[2]
        fund(a0, 100_000)
        a1 = W().address(1)
        assert 'Ask for a new one' in c.get('/receive')[2]         # vault 0 has its payment on the way
        assert c.post('/receive/new', {})[0] == 303 and a1 in c.get('/receive')[2]
        fund(a1, 30_000)
        mine()
        r = W().spend(0, [(faucet('getnewaddress'), 20_000)])
        W().last = None
        body = c.get('/vault/0')[2]
        assert 'Changed your mind?' in body and 'action="/vault/0/broadcast"' in body, body
        code, _, body = c.get('/close')
        assert code == 200 and 'cannot be closed now' in body and 'name="p' not in body, body
        ses().ask.pop(('close', 'regtest'), None)
        assert c.post('/close', {})[:2] == (303, '/close') and os.path.exists(os.path.join(d, 'wallet.json'))
        W().broadcast(0)
        W().last = None
        code, _, body = c.get('/close')                 # sent, in the mempool: not yet either
        assert code == 200 and 'cannot be closed yet' in body and '1 confirmation' in body and 'name="p' not in body, body
        mine()
        before = W().scan()
        print('no closing while a spend is signed and not sent, or sent and not confirmed: ok')

        # taking it off: the words on request, three typed back, then nothing left of it but the token
        code, _, body = c.get('/close')
        which = ses().ask[('close', 'regtest')]
        assert code == 200 and all(f'name="p{k}"' in body for k in which) and 'class="words"' not in body, body
        assert 'action="/words"' not in body and 'show them' not in body, body
        assert c.post('/words', {})[0] == 404                   # the words are on no disk: nothing shows them
        code, _, body = c.post('/close', typed(phrase, which, wrong=True))
        assert code == 200 and 'nothing was erased' in body and W() and ses().ask[('close', 'regtest')] == which, body
        code, _, body = c.post('/close', typed(phrase, [k for k in range(12) if k not in which]))   # right, elsewhere
        assert code == 200 and 'nothing was erased' in body and W(), body
        code, where, _ = c.post('/close', typed(phrase, which))
        assert (code, where) == (303, '/?done=closed'), (code, where, _)
        assert W() is None and W(cl=other) is None and files(d) == (['vaults', 'web-url.txt'] if os.path.exists(os.path.join(d, 'web-url.txt'))
                                              else ['vaults'], []), files(d)
        code, _, body = c.get('/?done=closed')
        assert code == 200 and 'Wallet closed' in body and 'New wallet' in body, body
        print('close: ok')

        # importing the words: everything back from the chain, the spend with change included
        code, _, body = c.get('/import')
        assert code == 200 and 'name="block" value="0"' in body, body
        for words, why in (('abandon ' * 12, 'checksum'), ('one two three', 'write the 12 words'),
                           (' '.join(phrase.split()[:11] + ['qwerty']), 'Word 12 is not in the BIP39')):
            code, _, body = c.post('/import', {'words': words, 'block': '0'})
            assert code == 200 and why in body and W() is None, (why, body)
        code, _, body = c.post('/import', {'words': phrase, 'block': str(node.tip() + 5)})
        assert code == 200 and 'first block' in body and W() is None, body
        ses(other).wallets['regtest'] = [object(), web._clock(), web._clock()]   # one that kept the wallet closed meanwhile
        code, where, _ = c.post('/import', {'words': '  ' + phrase.upper().replace(' ', '\n') + ' ', 'block': '0'})
        assert (code, where) == (303, '/?done=restored'), (code, where, _)
        assert 'regtest' not in ses(other).wallets
        after = W().last
        assert after['total'] == before['total'], (after['total'], before['total'])
        assert [(v['address'], v['status']) for v in after['vaults']] == [(v['address'], v['status']) for v in before['vaults']]
        rb = W().record(0)
        assert rb['recovered'] and (rb['txid'], rb['change'], rb['change_vault']) == (r['txid'], r['change'], r['change_vault'])
        assert W().last['scanned'] > 100                  # the first scan after an import looks further
        assert 'Look 100 vaults further' in c.get('/vaults')[2]
        assert c.post('/rescan', {'deep': '1'})[:2] == (303, '/vaults?show=all&done=deep')
        assert 'Read 1' in c.get('/vaults?show=all&done=deep')[2]
        code, _, body = c.get('/?done=restored')
        assert code == 200 and 'Wallet restored' in body, body
        print('import: ok')

        # the history: rows by day that open in place, and its filters
        code, _, body = c.get('/history')
        assert code == 200 and body.count('<details class="hx">') == 3 and 'Today' in body, body
        assert 'Sent · Vault 0' in body and 'Received · Vault 0' in body and 'Received · Vault 1' in body, body
        assert f'↺ {r["change"]:,} → Vault {r["change_vault"]}' in body and r['txid'] in body, body
        bals = re.findall(r'balance ([0-9,]+)<', body)    # the newest row ends at the wallet's balance
        assert len(bals) == 3 and bals[0] == f"{W().last['total']['balance']:,}" and bals[-1] in ('100,000', '30,000'), bals   # both paid in one block
        body = c.get('/history?kind=received')[2]
        assert body.count('<details class="hx">') == 2 and 'Sent ·' not in body, body
        body = c.get('/history?kind=sent&vault=1')[2]
        assert '<details class="hx">' not in body and 'No movements with this filter' in body, body
        body = c.get('/history?vault=1')[2]
        assert body.count('<details class="hx">') == 1 and 'Received · Vault 1' in body, body
        print('history: ok')

        # Catalan: Preferences sets a cookie (and nothing for a value it does not know)
        code, where, _ = c.post('/preferences', {'lang': 'ca', 'unit': 'sats', 'net': 'regtest'})
        assert (code, where) == (303, '/preferences?done=saved'), (code, where)
        assert any(x.startswith('pqsbw_lang=ca;') for x in c.set) and any(x.startswith('pqsbw_net=regtest;') for x in c.set), c.set
        c.post('/preferences', {'lang': 'xx', 'unit': 'eur', 'net': 'main'})
        assert c.set == [], c.set
        c.extra = '; pqsbw_lang=ca'
        assert 'Preferències desades' in c.get('/preferences?done=saved')[2]
        body = c.get('/history')[2]
        assert '<html lang="ca">' in body and 'Avui' in body and 'Enviat · Vault 0' in body and 'Rebut · Vault 1' in body, body
        bals = re.findall(r'saldo ([0-9.]+)<', body)
        assert len(bals) == 3 and bals[0] == f"{W().last['total']['balance']:,}".replace(',', '.'), bals
        body = c.get('/')[2]
        assert 'Saldo confirmat' in body and 'Rebre' in body and '>Preferències</a>' in body, body
        body = c.get('/vault/0')[2]
        assert 'Despesa signada' in body and 'reconstruïda de la cadena' in body and 'Gastada' in body, body
        assert 'Tanca la cartera' in c.get('/close')[2]
        assert c.post('/close', typed(phrase, ses().ask[('close', 'regtest')], wrong=True))[2].count("no s&#x27;ha esborrat res") == 1 and W()
        c.extra = ''
        assert 'Confirmed balance' in c.get('/')[2]
        print('catalan: ok')

        # BTC: every amount in it, and a send form typed in it; the wallet still counts in sats
        bal = W().last['total']['balance']
        c.extra = '; pqsbw_unit=btc'
        body = c.get('/')[2]
        assert f'{bal // 10**8}.{bal % 10**8:08d}<small>BTC</small>' in body, body
        bals = re.findall(r'balance ([0-9.]+)<', c.get('/history')[2])
        assert bals[0] == f'{bal // 10**8}.{bal % 10**8:08d}', bals
        ready = next(v for v in W().scan()['vaults'] if v['status'] == 'protected')
        i, to = ready['index'], faucet('getnewaddress')
        body = c.get(f'/send?v={i}')[2]
        assert 'Amount (BTC)' in body and 'name="unit" value="btc"' in body, body
        code, _, body = c.post(f'/send/{i}', {'n': '1', 'unit': 'btc', 'to0': to, 'amt0': '0,0001', 'rate': '2', 'action': 'check'})
        assert code == 200 and 'Check the spend' in body and '0.00010000' in body and 'name="unit" value="btc"' in body, body
        body = c.post(f'/send/{i}', {'n': '1', 'unit': 'btc', 'to0': to, 'amt0': '0.000000001', 'rate': '2', 'action': 'check'})[2]
        assert 'not an amount in BTC' in body, body
        body = c.post(f'/send/{i}', {'n': '1', 'unit': 'sats', 'to0': to, 'amt0': '10000', 'rate': '2', 'action': 'edit'})[2]
        assert 'value="0.0001"' in body, body       # a form written in sats, the unit changed meanwhile: now in BTC
        assert W().vault(i)['status'] == 'protected'
        c.extra = ''
        print('unit: ok')

        # fees on the page: a rate that is no number is said so; a high fee needs its box; Sign signs only the plan the
        # summary showed, at its exact rate
        for bad in ('inf', 'abc'):
            code, _, body = c.post(f'/send/{i}', {'n': '1', 'unit': 'sats', 'to0': to, 'amt0': '1000', 'rate': bad, 'action': 'check'})
            assert code == 200 and 'is not a number of sat/vB' in body and 'Check the spend' not in body, body
        code, _, body = c.post(f'/send/{i}', {'n': '1', 'unit': 'sats', 'to0': to, 'amt0': '1000', 'rate': '2', 'action': 'check'})
        assert code == 200 and 'This fee is high: it is ' in body and 'name="high_fee" value="yes" required' in body, body
        sign = re.search(rf'action="/send/{i}/sign">(.*?)</form>', body).group(1)
        form = {k: html.unescape(v) for k, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', sign)}
        assert form['rate'] == '2.0' and len(form['plan']) == 32 and form['amt0'] == '1000', form
        which = ses().ask[('sign', 'regtest')]
        assert 'To sign, type these three of your 12 words.' in body and all(f'name="p{k}"' in sign for k in which), body
        ses().misses.pop('regtest', None)
        others = [k for k in range(12) if k not in which]           # no words, one wrong, right ones at other places
        for words in ({}, typed(phrase, which, wrong=True), typed(phrase, others)):     # : nothing is signed
            code, _, body = c.post(f'/send/{i}/sign', dict(form, high_fee='yes', **words))
            assert code == 200 and 'A word is not the right one: nothing was signed.' in body and W().record(i) is None, body
            assert ses().ask[('sign', 'regtest')] == which and 'Check the spend' in body, body
        assert ses().misses['regtest'] == 3
        assert other.post('/open', {'words': phrase})[0] == 303    # another browser, which was asked nothing
        code, _, body = other.post(f'/send/{i}/sign', dict(form, high_fee='yes', **typed(phrase, which)))
        assert code == 200 and 'nothing was signed' in body and W().record(i) is None, body
        form.update(typed(phrase, which))
        code, _, body = c.post(f'/send/{i}/sign', form)
        assert code == 400 and 'is high' in body and W().record(i) is None, body
        code, _, body = c.post(f'/send/{i}/sign', dict(form, high_fee='yes', plan='0' * 32))
        assert code == 400 and 'not the one you checked' in body and W().record(i) is None, body
        code, _, body = c.post(f'/send/{i}/sign', dict(form, high_fee='yes', amt0='1001'))
        assert code == 400 and 'not the one you checked' in body and W().record(i) is None, body
        code, where, _ = c.post(f'/send/{i}/sign', dict(form, high_fee='yes'))
        assert (code, where) == (303, f'/vault/{i}?done=signed') and W().record(i)['amount'] == 1_000, (code, where)
        assert ('sign', 'regtest') not in ses().ask              # the three words are asked anew for the next one
        assert 'regtest' not in ses().misses                    # and the wrong ones before count no more
        W().last = None
        print('fees on the page: ok')

        # Sign and send, the main button: it signs the plan shown and sends it at once; if sending fails, the spend is
        # saved and the page says so; Only sign keeps it to send later
        ready = []
        for _ in range(2):
            assert c.post('/receive/new', {})[0] == 303
            j, aj = W().receive(peek=True)
            fund(aj, 50_000)
            ready.append(j)
        mine()
        W().last = None

        def review(j):
            body = c.post(f'/send/{j}', {'n': '1', 'unit': 'sats', 'to0': to, 'amt0': '20000', 'rate': '2', 'action': 'check'})[2]
            assert ('name="then" value="send">Sign and send (regtest)' in body and 'name="then" value="keep"' in body), body
            sign = re.search(rf'action="/send/{j}/sign">(.*?)</form>', body).group(1)
            return dict({k: html.unescape(v) for k, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', sign)},
                        **typed(phrase, ses().ask[('sign', 'regtest')]))
        j, k2 = ready
        code, where, _ = c.post(f'/send/{j}/sign', dict(review(j), then='send'))
        assert (code, where) == (303, f'/vault/{j}?done=broadcast') and W().record(j)['broadcast'], (code, where)
        W().last = None
        assert 'Spend sent: it is in the mempool now.' in c.get(f'/vault/{j}?done=broadcast')[2]
        form = review(k2)

        class Down:                             # a chain source that does not answer at all
            def __getattr__(self, name):
                def fail(*a, **k):
                    raise web.ChainError("cannot read the node's cookie: is the node running?")
                return fail
        up = W().node

        def unsendable(i):                      # sending fails because the chain source went down
            W().node = Down()
            raise web.ChainError('sendrawtransaction: no peers')
        W().broadcast = unsendable
        try:
            code, _, body = c.post(f'/send/{k2}/sign', dict(form, then='send'))
        finally:
            del W().broadcast
            W().node = up
        assert code == 200 and 'could not be sent: sendrawtransaction: no peers' in body and 'action="/vault/' in body, body
        assert 'The chain could not be read now' in body and W().record(k2)['hex'] in body, body
        assert W().record(k2) and not W().record(k2)['broadcast'] and 'style=' not in body
        W().last = None
        body = c.get(f'/vault/{k2}?done=unsent')[2]       # with the chain back: the movements, and no note with no reason
        assert 'could not be sent' not in body and 'The chain could not be read' not in body, body
        assert 'Send it now (regtest)' in body and 'Movements' in body, body
        print('sign and send: ok')

        # a stop of the page removes the solver's job files, which hold a vault's secrets
        jd = os.path.join(d, 'vaults', '9.jobs')
        os.makedirs(jd, mode=0o700)
        open(os.path.join(jd, 'x.qsbjob'), 'w').write('secret')
        busy = os.path.join(d, 'vaults', '8.jobs')     # another process signs vault 8: its files stay
        os.makedirs(busy, mode=0o700)
        open(os.path.join(busy, 'x.qsbjob'), 'w').write('secret')
        held = os.open(os.path.join(d, 'vaults', '8.lock'), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(held, fcntl.LOCK_EX)
        mine7 = os.path.join(d, 'vaults', '7.jobs')     # vault 7 this page signs: its own signing holds the lock
        os.makedirs(mine7, mode=0o700)
        open(os.path.join(mine7, 'x.qsbjob'), 'w').write('secret')
        held7 = os.open(os.path.join(d, 'vaults', '7.lock'), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(held7, fcntl.LOCK_EX)
        W()._signing.add(7)
        solver = os.path.join(tmp, 'search_cpu')        # stands for PQSB's solver, a child of this process
        shutil.copy('/bin/sleep', solver)
        kid = subprocess.Popen([solver, '60'])
        try:
            web.stop_signing(site)
            assert kid.wait(timeout=5) == -15, kid.returncode     # stopped with SIGTERM
            assert not os.path.exists(jd) and os.path.exists(os.path.join(busy, 'x.qsbjob')) and not os.path.exists(mine7)
        finally:
            if kid.poll() is None:
                kid.kill()
            os.close(held)
            os.close(held7)
            W()._signing.discard(7)
        web.stop_signing(site)
        assert not os.path.exists(busy)
        # with `jobs` (a folder in memory, on a server), the page's wallets keep their job files there
        mem = tempfile.mkdtemp(dir=tmp)
        ja = web.App(d, 'regtest', node, jobs=mem)
        assert ja.open(' '.join(W()._words)).store.jobs(0) == ja.store.jobs(0)
        assert ja.store.jobs(0).startswith(mem + os.sep) and W().store.jobs(0) == os.path.join(d, 'vaults', '0')
        print('stop: ok')

        # the chain server, changed in Preferences, with three of the words (whom the wallet believes about its coins
        # matters as much as signing): an Esplora server that answers is kept in the wallet's config.json and read
        # from at once; one that does not changes nothing; the default takes the file away
        from tests.esplora_fake import FakeEsplora
        fake = FakeEsplora(node)

        def chain(form, net='regtest', words=None):
            """The chain form with the three words it asked (Preferences shown first when it asked none)."""
            if ('chain', net) not in ses().ask:
                c.get('/preferences')
            return c.post('/preferences/chain', dict(form, **(words or typed(phrase, ses().ask[('chain', net)]))))
        ses().wallets['signet'] = ses().wallets['regtest']          # the wallet this browser opened, under that name
        try:
            body = c.get('/preferences')[2]
            assert 'It reads the regtest chain from Bitcoin Core' in body and 'name="chain" value="default" checked' in body, body
            asked = ses().ask[('chain', 'regtest')]
            assert 'To change it, type these three of your 12 words.' in body and all(f'name="p{k}"' in body for k in asked), body
            before = W().scan()['total']
            for words in (typed(phrase, asked, wrong=True), typed(phrase, [k for k in range(12) if k not in asked])):
                code, _, body = chain({'chain': 'esplora', 'esplora': fake.url, 'esplora_mine': 'yes'}, words=words)
                assert code == 200 and 'nothing changed' in body and ses().ask[('chain', 'regtest')] == asked, body
                assert not os.path.exists(os.path.join(d, 'config.json')) and app.node is node
            code, _, body = chain({'chain': 'esplora', 'esplora': 'http://127.0.0.1:9'})
            assert code == 200 and 'Could not connect, so nothing changed' in body and 'value="http://127.0.0.1:9"' in body, body
            assert not os.path.exists(os.path.join(d, 'config.json')) and app.node is node
            body = chain({'chain': 'bitcoind', 'rpc': 'http://127.0.0.1:9', 'rpc_user': '', 'rpc_password': 'x'})[2]
            assert 'needs its address' in body and app.node is node, body
            app.network = 'signet'          # a regtest server named for signet: refused, nothing changes
            code, _, body = chain({'chain': 'esplora', 'esplora': fake.url}, 'signet')
            assert code == 200 and 'That server is on regtest, not on signet, so nothing changed' in body, body
            assert not os.path.exists(os.path.join(d, 'config.json')) and app.node is node
            assert 'list="esplora-servers"' in body and '<option value="https://blockstream.info/signet/api">' in body, body
            body = c.get('/preferences')[2]     # the network's public server, written in the field
            assert 'name="esplora" value="https://mempool.space/signet/api"' in body, body
            app.network = 'regtest'
            assert 'esplora-servers' not in c.get('/preferences')[2]     # regtest has no public server
            app.use(Esplora('http://127.0.0.1:9', 'regtest'))           # a source that fails: the page says where to change it
            code, _, body = c.get('/')
            assert code == 400 and 'cannot reach the Esplora server' in body and 'href="/preferences#chain"' in body, (code, body)
            app.use(node)
            code, where, _ = chain({'chain': 'esplora', 'esplora': fake.url})
            assert (code, where) == (303, '/preferences?done=chain'), (code, where)
            assert isinstance(app.node, Esplora) and W().node is app.node and ('chain', 'regtest') not in ses().ask
            assert oct(os.stat(os.path.join(d, 'config.json')).st_mode & 0o777) == '0o600'
            body = c.get('/preferences?done=chain')[2]
            assert f'Connected: it reads the chain from Esplora, {fake.url}' in body and 'value="esplora" checked' in body, body
            assert 'no default server to ask too' in body, body         # regtest: no one else to ask
            assert json.load(open(os.path.join(d, 'config.json')))['esplora_mine'] is False
            app.network = 'signet'          # a single server on signet: the default ones are asked too, and named
            body = c.get('/preferences')[2]
            assert ('also asks https://mempool.space/signet/api and https://blockstream.info/signet/api about it' in body
                    and 'name="esplora_mine" value="yes">' in body), body
            app.network = 'regtest'
            assert chain({'chain': 'esplora', 'esplora': fake.url, 'esplora_mine': 'yes'})[0] == 303
            assert json.load(open(os.path.join(d, 'config.json')))['esplora_mine'] is True and app.node.mine
            assert 'Marked as your own server' in c.get('/preferences')[2]
            seen = 'a link to mempool.space tells mempool.space which transaction you look at'
            app.network = 'signet'          # a source of one's own sees nothing: History says what a link tells
            assert seen in c.get('/history')[2]
            app.network = 'regtest'         # regtest: no links, no note
            assert seen not in c.get('/history')[2]
            assert W().scan()['total'] == before and 'Confirmed balance' in c.get('/')[2]
            code, where, _ = chain({'chain': 'default'})
            assert (code, where) == (303, '/preferences?done=chain') and app.node is node
            assert not os.path.exists(os.path.join(d, 'config.json'))
        finally:
            fake.close()
            app.network = 'regtest'
            ses().wallets.pop('signet', None)
        print('chain server: ok')

        # another network: its own wallet (none here), picked in Preferences
        sd = os.path.join(tmp, 'signet')
        site.apps['signet'] = web.App(sd, 'signet', Syncing(node, False))
        body = c.get('/preferences')[2]
        assert 'name="net" value="signet"' in body and 'no wallet yet' in body and 'offers only' not in body, body
        code, where, _ = c.post('/preferences', {'net': 'signet', 'lang': 'en', 'unit': 'sats'})
        assert (code, where) == (303, '/'), (code, where)
        c.extra = '; pqsbw_net=signet'
        body = c.get('/')[2]
        assert 'No wallet' in body and '>signet</a>' in body, body
        code, _, body = c.post('/receive/new', {'page_net': 'regtest'})     # a regtest page's form, once signet is picked
        assert code == 400 and 'That page was of regtest, and the wallet is now on signet' in body, body
        c.extra = '; pqsbw_net=nowhere'          # a network the server does not offer: the first one
        assert 'Confirmed balance' in c.get('/')[2]
        c.extra = ''
        print('network: ok')

        # mainnet: real bitcoin. A band on every page, a box to tick before a wallet is made or imported, bc1 addresses
        md = os.path.join(tmp, 'mainnet')
        site.apps['mainnet'] = web.App(md, 'mainnet', Syncing(node, False))
        assert 'real bitcoin, with a wallet nobody has audited' in c.get('/preferences')[2]
        c.extra = '; pqsbw_net=mainnet'
        body = c.get('/')[2]
        assert 'class="net real"' in body and 'This wallet has not been audited' in body and 'No wallet' in body, body
        body = c.get('/import')[2]
        assert 'type="checkbox" name="risk" value="yes" required' in body, body
        code, _, body = c.post('/import', {'words': phrase, 'block': '0'})
        assert code == 200 and 'Tick the box first' in body and not os.path.exists(os.path.join(md, 'wallet.json')), body
        m = site.apps['mainnet']
        assert 'This is real bitcoin' in c.get('/new')[2]
        mp, mw, _ = ses().pending['mainnet']
        assert 'name="risk"' in c.get('/new?step=2')[2]
        code, _, body = c.post('/new', typed(mp, mw))
        assert code == 200 and 'Tick the box first' in body and not os.path.exists(os.path.join(md, 'wallet.json')), body
        code, where, _ = c.post('/new', dict(typed(mp, mw), risk='yes'))
        assert (code, where) == (303, '/?done=new') and W('mainnet').network == 'mainnet', (code, where)
        assert W('mainnet').address(0).startswith('bc1q') and len(W('mainnet').address(0)) == 62, W('mainnet').address(0)
        W('mainnet').fee_rate = lambda: 3.0                # what a spend costs at today's rate, on receive
        assert c.post('/receive/new', {})[0] == 303
        body = c.get('/receive')[2]
        size = W('mainnet').spend_cost(0)[0]
        assert 600 < size < 2000 and f'({size:,} vB)' in body and 'Spending this vault will cost about' in body, (size, body)
        del W('mainnet').fee_rate
        for k in range(GAP - 2):                # vault 0 was given above: New address up to GAP - 1 unpaid, then a note
            assert c.post('/receive/new', {})[:2] == (303, '/receive')
        code, _, body = c.post('/receive/new', {})
        assert code == 200 and 'There is no new address yet: the last 19 given' in body, body
        assert 'action="/receive/new"' not in body and W('mainnet').issued == GAP - 1 and W('mainnet').address(0) in body, W('mainnet').issued
        W('mainnet')._reserved = lambda: set(range(W('mainnet').issued))       # and none of them free: kept for spends not sent
        try:
            code, _, body = c.post('/receive/new', {})
        finally:
            del W('mainnet')._reserved
        assert code == 200 and 'the empty ones are kept for spends signed and not sent' in body, body
        assert 'action="/receive/new"' not in body and 'Every address given' not in body, body
        c.extra = '; pqsbw_net=signet'
        assert 'class="real"' not in c.get('/')[2]
        c.extra = ''
        print('mainnet: ok')

        # the address works once: it opens a session, and the file then holds the next one; the old one says so
        used = c.enter()
        assert web.read_url(site.url_file)[1] != used
        code, _, body = c.go('GET', f'/?t={used}', token=False)
        assert code == 403 and 'That address was used already' in body and 'web-url.txt' in body, body
        assert c.get(f'/?t={used}')[:2] == (303, '/')       # with a session open, an old address only goes home
        now = web.read_url(site.url_file)[1]
        assert c.go('GET', f'/?t={now}%C3%A9', token=False)[0] == 403          # not the token, and no crash
        assert c.go('GET', f'/?t={now[:-1]}', token=False)[0] == 403
        other = Client(site)                                # ...and a wrong one does not spend the right one
        assert other.sid != c.sid and len(site.sessions) >= 2
        # a name of its own: another host is refused, and the token is not spent by it
        c.host = f'127.0.0.1:{site.port}'
        now = web.read_url(site.url_file)[1]
        assert c.get('/')[0] == 421 and c.go('GET', f'/?t={now}', token=False)[0] == 421
        c.host = site.hosts[0]
        assert web.read_url(site.url_file)[1] == now and c.get('/')[0] == 200
        # pqsbw url: a new token, and the one before stops working
        fresh = web.write_url(site.url_file, site.hosts[0])
        assert fresh.startswith(f'http://pqsbw.localhost:{site.port}/?t=')
        assert c.go('GET', f'/?t={now}', token=False)[0] == 403 and c.go('GET', fresh[len(f'http://{site.hosts[0]}'):], token=False)[0] == 303
        # a session unused for SESSION_IDLE ends
        site.sessions[other.sid].last -= web.SESSION_IDLE + 1
        assert other.get('/')[0] == 403 and other.sid not in site.sessions
        # entering again from a browser with a session ends that one: nobody else has its id
        before = c.sid
        code, where, _ = c.go('GET', f'/?t={web.read_url(site.url_file)[1]}')
        got = [x for x in c.set if x.startswith(f'{site.cookie()}=')]
        assert (code, where) == (303, '/') and len(got) == 1 and before not in site.sessions, (code, where, c.set)
        c.sid = got[0].split(';')[0].split('=', 1)[1]
        assert c.sid in site.sessions and c.get('/')[0] == 200
        # a new token at every start of the page: the one before opens nothing, and the running page is not touched
        uf, sd = os.path.join(tmp, 'start-url.txt'), os.path.join(tmp, 'start')
        s1, h1 = web.start([('regtest', sd, node, None)], 0, uf)
        h1.server_close()
        first = web.read_url(uf)[1]
        s2, h2 = web.start([('regtest', sd, node, None)], 0, uf)
        h2.server_close()
        assert web.read_url(uf)[1] != first and s2.enter(first) is None and web.Handler.site is site
        print('the address works once, a name of its own, sessions that end, a new token at every start: ok')

        # logging out: the session ends on the server too, so the old cookie opens nothing; other sessions stay
        third = Client(site)
        code, where, _ = c.post('/logout', {})
        assert (code, where) == (303, '/?out=1') and any(x.startswith(f'{site.cookie()}=;') and 'Max-Age=0' in x for x in c.set), c.set
        assert c.sid not in site.sessions and c.get('/history')[0] == 403 and c.post('/rescan', {})[0] == 403
        assert third.get('/')[0] == 200
        code, _, body = c.go('GET', '/?out=1', token=False)
        assert code == 403 and 'You logged out' in body and 'web-url.txt' in body and 'Confirmed balance' not in body, body
        assert c.go('GET', '/history', token=False)[0] == 403 and c.go('POST', '/rescan', {}, token=False)[0] == 403
        assert c.go('GET', '/style.css', token=False)[0] == 200
        body = third.get('/preferences')[2]
        assert f'this one included: {len(site.sessions)}.' in body and 'name="all" value="1"' in body, body
        fourth = Client(site)
        code, where, _ = third.post('/logout', {'all': '1'})
        assert (code, where) == (303, '/?out=1') and not site.sessions, (code, where, site.sessions)
        assert third.get('/')[0] == 403 and fourth.get('/')[0] == 403
        print('logout, of this browser or of every session: ok')

        # a folder of 0.8.9 or before, with its words in seed.json: shown once more on request, and erased from the disk
        # once they are typed right
        od = os.path.join(tmp, 'old', 'regtest')
        os.makedirs(os.path.join(od, 'vaults'), mode=0o700)
        po = bip39.new_phrase()
        with open(os.path.join(od, 'seed.json'), 'w') as f:
            f.write(json.dumps(dict(scheme='pqsb-wallet/v1', network='regtest', phrase=po, birth=node.tip(), created=1),
                               indent=1) + '\n')
        so, ho = web.start([('regtest', od, node, None)], 0, os.path.join(tmp, 'old', 'web-url.txt'))
        threading.Thread(target=ho.serve_forever, daemon=True).start()
        try:
            co = Client(so)
            code, _, body = co.get('/')
            assert code == 200 and 'comes from an earlier version' in body and 'action="/words"' in body, body
            code, _, body = co.post('/words', {})
            assert code == 200 and all(f'</span>{x}</li>' in body for x in po.split()), body
            code, _, body = co.post('/open', {'words': phrase})
            assert code == 200 and 'not the 12 words' in body and os.path.exists(os.path.join(od, 'seed.json')), body
            code, where, _ = co.post('/open', {'words': po})
            assert (code, where) == (303, '/') and not os.path.exists(os.path.join(od, 'seed.json')), (code, where)
            assert files(od) == (['vaults', 'wallet.json'], []), files(od)
            assert only_names(open(os.path.join(od, 'wallet.json')).read())
            assert 'Confirmed balance' in co.get('/')[2]
            body = Client(so).get('/')[2]           # another browser: the words, typed; nothing else offered
            assert 'Open the wallet' in body and 'earlier version' not in body and 'action="/words"' not in body, body
        finally:
            ho.shutdown()
            ho.server_close()
        print('a wallet of 0.8.9: its words shown once more on request, then erased from the disk: ok')

        # a folder with the spends of another wallet takes no new words
        os.makedirs(os.path.join(tmp, 'x', 'vaults'))
        open(os.path.join(tmp, 'x', 'vaults', '3.json'), 'w').write('{}')
        try:
            Wallet.create(os.path.join(tmp, 'x'), 'regtest', phrase)
            raise AssertionError('made a wallet over the spends of another')
        except WalletError as x:
            assert 'another wallet' in str(x)
        print('all passed')
    finally:
        if httpd:
            httpd.shutdown()
        shutil.rmtree(tmp)


if __name__ == '__main__':
    main()
