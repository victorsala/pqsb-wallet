"""The wallet's web page: python3 -m pqsbw serve. It listens where pqsbw/config.py says (127.0.0.1 by default).

The address of the page (http://pqsbw.localhost:PORT, a name of its own, so that its cookie does not go to the services
opened as 127.0.0.1 or localhost) opens with no key: its only door is the first page, which asks for 12 words or makes
new ones. A browser gets a cookie when it opens a wallet, and the cookie is worth nothing once that wallet closes. A
Host the config does not list is refused. No JavaScript: the Content-Security-Policy allows none. The lock secrets are never on a
page. The 12 words are on one only when a new wallet is made.

The server keeps no wallet. A browser opens one by typing its 12 words, any 12 words: the wallet is rebuilt from the
chain (its vaults, balances and spends), held in memory while that browser has it open, and forgotten when it closes.
Nobody can take a place that someone else then needs: there is none. Or a browser makes a new one (12 words, then three
of them typed back). With one open, home has the totals and four big buttons (Receive, Send, Vaults, History).

One page serves every network of the config (Site), each with its own folder and node (App). Preferences, at the top
of every page, picks the network, the language (English or Catalan, pqsbw/i18n.py) and the unit (sats or BTC), each
kept in a cookie; it also closes the wallet (this browser forgets it), as home does.
"""
import contextlib
import glob
import hmac
import html
import io
import json
import math
import os
import re
import secrets
import signal
import sys
import threading
import time
import traceback
import urllib.parse
import weakref
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import VERSION, bip39
from . import chain
from .chain import ChainError
from .config import BACKUP_ESPLORA, DEFAULT_ESPLORA, TEST_NETWORKS
from .i18n import (LANGS, UNITS, amount, amount_input, amount_n, count, day_label, lang, num, parse_amount, plural,
                   set_lang, set_unit, short_when, t, unit, unit_code)
from .core.store import job_folder, old_wallet, write_private
from .wallet import (GAP, HIGH_FEE_TIMES, RESTORE_GAP, Unpaid, Wallet, WalletError, coin_id, fingerprint, payments_of,
                     plan_id)

try:
    import qrcode
    import qrcode.image.svg
except ImportError:                                     # the page works without it, with no QR code
    qrcode = None

MAX_ROWS = 20
STATUS = {                                              # the name of each status, and what it means (in English: see t)
    'waiting': ('Ready to receive', 'address given, no payment yet'),
    'incoming': ('Incoming', 'a payment in the mempool, not confirmed'),
    'protected': ('Protected', 'a confirmed payment: it can be spent once'),
    'signed': ('Signed', 'the spend is signed but not sent'),
    'outgoing': ('Outgoing', 'the spend is in the mempool'),
    'spent': ('Spent', 'the spend is confirmed: this vault is no longer used'),
    'repeated': ('Paid twice', 'it got more than one payment: its one spend can take only one of them'),
    'exposed': ('Exposed', 'it holds a payment its one spend does not take: this wallet cannot spend it'),
    'alert': ('ALERT', 'spent by a transaction other than the one this wallet signed'),
    'elsewhere': ('Spent elsewhere', 'spent, after the wallet opened, by a transaction this copy did not sign. If you '
                                     'did not make it from another copy of the wallet, someone else has your words'),
    'unused': ('Unused', 'never given'),
}
WARN = ('alert', 'exposed', 'elsewhere', 'repeated')
_SVG = ('<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{}</svg>')
ICON = {                                                # the icon of each status in the list of vaults: inline SVG,
    'lock': '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',   # in the text colour
    'receive': '<path d="M12 4v11"/><path d="m7 10 5 5 5-5"/><path d="M5 20h14"/>',
    'clock': '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>',
    'send': '<path d="M12 20V9"/><path d="m7 14 5-5 5 5"/><path d="M5 4h14"/>',
    'used': '<circle cx="12" cy="12" r="8"/><path d="m6.5 6.5 11 11"/>',
    'warn': '<path d="M12 4 3 20h18z"/><path d="M12 10v4"/><path d="M12 17h.01"/>',
    'free': '<circle cx="12" cy="12" r="7" stroke-dasharray="3 3"/>',
}
STATUS_ICON = {'waiting': ('receive', 'out'), 'incoming': ('clock', 'wait'), 'protected': ('lock', ''),
               'signed': ('send', 'wait'), 'outgoing': ('send', 'wait'), 'spent': ('used', 'dead'), 'unused': ('free', 'dead'),
               **{s: ('warn', 'bad') for s in WARN}}
ORIGIN = {'import': 'read from the chain when the wallet opened: it was already there, and only the one with the words '
                    'can spend a vault',
          'change': 'rebuilt from the chain: this copy did not sign it, but its change goes to a new vault only the one '
                    'with the words knows'}
BIP39_ERRORS = {'a phrase has 12 words': 'write the 12 words',
                'the checksum does not match: a word is wrong': 'the checksum does not match: a word is wrong or out of '
                                                                'place'}
NEW_WORDS_FOR = 30 * 60                                 # seconds a new phrase waits to be written down
LANG_COOKIE, NET_COOKIE, UNIT_COOKIE = 'pqsbw_lang', 'pqsbw_net', 'pqsbw_unit'     # the preferences
KEEP = '; HttpOnly; SameSite=Strict; Path=/; Max-Age=31536000'
ABOUT_NET = {'regtest': 'a private test chain of this machine, with coins made on demand',
             'signet': 'the public test network: its coins have no value',
             'mainnet': 'real bitcoin, with a wallet nobody has audited: only what you can afford to lose'}
EXPLORER = {'signet': 'https://mempool.space/signet/tx/', 'mainnet': 'https://mempool.space/tx/'}   # regtest has none
RISK = 'Real bitcoin. This wallet has not been audited: put in it only what you can afford to lose.'
FINGERPRINT = ('The fingerprint of this wallet: the same 12 words always show the same one. If it is not the one you '
               'wrote down, a word is wrong: close it and type them again.')
UNSENT = ('<b>Changed your mind?</b> You can leave it unsent: the coins stay in this vault. While the wallet is open, this '
          'vault makes no other spend, as a second signature would reveal more of its secrets. But this spend is kept '
          'only while the wallet is open: leave it without sending it, and it is forgotten.')
CSP = "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
with open(os.path.join(os.path.dirname(__file__), 'style.css'), encoding='utf-8') as _f:
    CSS = _f.read()


def e(x):
    return html.escape(str(x), quote=True)


def signed_amount(v):
    return ('+' if v > 0 else '−' if v < 0 else '') + amount_n(abs(v))


def status(s):
    name, why = STATUS.get(s, (s, ''))
    return f'<span class="st st-{e(s)}" title="{e(t(why))}">{e(t(name))}</span>'


def status_why(s):
    return t(STATUS.get(s, ('', s))[1])


def short(txid):
    return f'<span class="mono" title="{e(txid)}">{e(txid[:10])}…{e(txid[-6:])}</span>'


def short_addr(a):
    return f'{a[:10]}…{a[-6:]}'


def grouped(addr):
    return ' '.join(addr[k:k + 4] for k in range(0, len(addr), 4))


def qr_svg(addr):
    """The address as a QR code, an inline SVG (allowed by the CSP, unlike scripts). Upper case: a bech32 address is
    the same in upper case, and a QR code holds it in its smaller alphanumeric mode."""
    if not qrcode:
        return ''
    img = qrcode.make(addr.upper(), image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2,
                      error_correction=qrcode.constants.ERROR_CORRECT_M)
    b = io.BytesIO()
    img.save(b)
    svg = b.getvalue().decode()
    svg = svg[svg.index('<svg'):]
    label = e(t('QR code of the address')).replace('\\', '\\\\')
    return re.sub(r'<svg [^>]*?(viewBox="[^"]+")[^>]*>',
                  f'<svg \\1 xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{label}">', svg, count=1)


def bip39_error(x):
    m = re.fullmatch(r'word (\d+) is not in the BIP39 list', str(x))
    return t('Word {n} is not in the BIP39 word list', n=m.group(1)) if m else t(BIP39_ERRORS.get(str(x), str(x)))


def three():
    return sorted(secrets.SystemRandom().sample(range(12), 3))


class Dropped(Exception):
    """Three words typed wrong MISSES times in a row: the wallet was closed (Site.missed)."""


class App:
    """One network: its folder (the chain server picked in Preferences, config.json, and by default the solver's job
    files), its chain source (pqsbw/chain.py) and the wallets open on it now. No wallet is kept: a browser opens one
    with its words (open), and it goes once no browser has it. default: makes the source of the config, for
    Preferences to go back to; with none, the page cannot change the source. jobs: the folder the config names for the
    solver's job files; by default one in memory, or else jobs/ in the folder (store.job_folder)."""
    def __init__(self, datadir, network, node, default=None, jobs=None):
        self.dir, self.network, self.node, self.default = datadir, network, node, default
        self.jobs = job_folder(jobs, datadir)
        self.lock = threading.Lock()
        self._on = None                     # the source whose block 0 was checked (open)
        self.signing = {}                   # a wallet's name (Wallet.check): the vault it is signing now, for a second click
        self.wallets = weakref.WeakValueDictionary()   # a name of the words (Wallet.check): the wallet open with them
        self.jobs.clean()                   # job files a signing left when the page died
        self.old = old_wallet(datadir)      # a wallet folder of 0.9.2 or before, which this version does not read

    def open(self, phrase, birth=0):
        """The wallet of these words, its coins read from block `birth` on: the one open with them already, in any
        browser (two browsers never sign one vault twice), or a new one. ValueError if they are not 12 words of
        BIP39; ChainError if the chain source is on another network."""
        if self._on is not self.node:       # once for each source: one of another chain shows nothing true
            chain.check_network(self.node, self.network)
            self._on = self.node
        w = Wallet(self.network, self.node, phrase, birth, self.jobs)
        got = self.wallets.get(w.check)
        if got is not None:
            got.read_from(birth)
            return got
        self.wallets[w.check] = w
        return w

    def from_block(self):
        """Whether the chain source reads from a first block on (a node of one's own): then a wallet can be opened
        from the block it was made at, which is faster. A server sends the whole history of an address anyway."""
        return bool(getattr(self.node, 'partial', False))

    def first_block(self):
        """The first block whose coins the source can still show: a pruned node has thrown the older ones away."""
        return self.node.first_block()

    def syncing(self):
        """(block, headers) while a node is still catching up with the network, else None. Not on regtest, whose
        node counts as catching up whenever its last block is a day old."""
        return None if self.network == 'regtest' else self.node.syncing()

    def use(self, node):
        """Read the chain from `node` from now on."""
        self.node = node
        for w in list(self.wallets.values()):
            w.node, w.last = node, None


READING = '<div class="reading" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div>'     # blocks lit one after another while a page waits (style.css)
NET_ORDER = ('regtest', 'signet', 'mainnet')      # as Preferences lists them: from play to real
WORDS_IDLE = 30 * 60                    # seconds an open wallet keeps its words unused
MISSES = 5                              # three words typed wrong this many times in a row: the wallet closes
class Browser:
    """A browser with something to remember: the one wallet it has open, or the words of a new one being written
    down. It begins when there is either (Site.attach gives it its cookie) and ends when there is neither. All of it
    in this memory only. Python cannot overwrite what it frees: a wallet
    closed is no longer used, but its words stay in the memory of the process, readable by root, until the server
    restarts."""
    def __init__(self):
        self.forget()

    def forget(self):
        self.wallet = None                  # [network, the wallet open with its words, last used]
        self.pending = None                 # (network, a new phrase being written down, the three asked back, when, block)
        self.ask = None                     # the three words the form to sign asked back
        self.misses = 0                     # those typed wrong so many times in a row


def _clock():
    """Seconds that count the time the machine sleeps too (a laptop's 12 hours unused are 12 hours)."""
    return time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time, 'CLOCK_BOOTTIME') else time.monotonic()


class Site:
    """What the networks' pages share: the port, the hosts a browser may write, the browsers with a wallet open and the language a
    visitor has until they pick one. apps: one App a network, the first being where the page opens."""
    def __init__(self, apps, port, hosts=None, lang='en'):
        self.apps = {a.network: a for a in apps}
        self.default = apps[0].network
        self.port = port
        self._hosts = list(hosts) if hosts else None
        self.lang = lang if lang in LANGS else 'en'
        self.csrf = secrets.token_hex(32)           # the form token, for this run of the page
        self.browsers = {}                          # the id in its cookie: Browser
        self._door = threading.Lock()

    @property
    def hosts(self):
        """The host:port a browser may write; by default only pqsbw.localhost and the page's port. Browsers send
        the cookies of 127.0.0.1 or localhost to every port of it, so to any other local service; those of
        pqsbw.localhost not to the services opened as 127.0.0.1 or localhost (cookies know no ports: one that listens on
        another port under this name gets them too)."""
        return self._hosts or [f'pqsbw.localhost:{self.port}']

    def cookie(self):
        """The name of a browser's cookie, one a port, so that two pages on one host do not overwrite each other's."""
        return f'pqsbw_{self.port}'

    def attach(self, br):
        """The id of a browser that begins to hold something: br has a wallet open, or new words being written down, and no id yet.
        None if it holds nothing, or has its id already."""
        with self._door:
            if not (br.wallet or br.pending) or any(x is br for x in self.browsers.values()):
                return None
            sid = secrets.token_urlsafe(32)
            self.browsers[sid] = br
            return sid

    def _expire(self):
        """A wallet unused for WORDS_IDLE is forgotten with its words; so is a new phrase not
        written down in NEW_WORDS_FOR. A browser that holds nothing is forgotten: its cookie opens nothing."""
        now, wall = _clock(), time.time()
        for s, br in list(self.browsers.items()):
            if br.wallet and now - br.wallet[2] > WORDS_IDLE:
                br.forget()
            elif br.pending and wall - br.pending[3] > NEW_WORDS_FOR:
                br.pending = None
            if not (br.wallet or br.pending):
                del self.browsers[s]

    def sweep(self):
        """What _expire does, with no request: the words leave on time even if nobody comes back (Server)."""
        with self._door:
            self._expire()

    def browser(self, sid):
        """The Browser of sid if it still holds something, else None."""
        with self._door:
            self._expire()
            for s, br in self.browsers.items():
                if same(s, sid):
                    return br
        return None

    def wallet(self, br):
        """(network, the wallet) br has open, or None; using it keeps its words WORDS_IDLE more."""
        with self._door:
            if not br.wallet:
                return None
            br.wallet[2] = _clock()
            return br.wallet[0], br.wallet[1]

    def keep(self, br, network, w):
        """w, open with its words, for br only: another browser types them too. The one wallet of br."""
        with self._door:
            br.forget()
            br.wallet = [network, w, _clock()]

    def forget(self, br):
        """br forgets everything (Close): its wallet and its words, new words being written down, the three words
        asked. Holding nothing, it ends: the browser is back at the first page."""
        with self._door:
            br.forget()

    def missed(self, br, wrong):
        """Count the three words typed in br: wrong, one more in a row; right, none. True once MISSES wrong in a row
        have made br forget the wallet: its 12 words are typed again."""
        with self._door:
            br.misses = br.misses + 1 if wrong else 0
            if br.misses < MISSES:
                return False
            br.forget()
            return True



def same(a, b):
    """a == b in constant time, for strings from a request (which may hold anything)."""
    return hmac.compare_digest(a.encode(), b.encode())


class Handler(BaseHTTPRequestHandler):
    server_version = 'pqsbw'
    sys_version = ''
    timeout = 60                        # seconds a connection may stay silent (a signing runs outside this)
    site: Site = None
    app: App = None                     # the network of the request being answered (_pick)
    browser: Browser = None             # the browser of the request (_browser): one that holds nothing has no cookie yet
    w: Wallet = None                    # the wallet this browser has open, while it has its words

    def log_message(self, fmt, *args):            # no URLs in the log
        pass

    # ------------------------------------------------------------ plumbing
    def _host_ok(self):
        return self.headers.get('Host', '') in self.site.hosts

    def _cookies(self):
        return cookies.SimpleCookie(self.headers.get('Cookie', ''))

    def _sid(self):
        c, name = self._cookies(), self.site.cookie()
        return c[name].value if name in c else ''

    def _browser(self):
        """The Browser of the request's cookie, or a new one, which gets its cookie only if the request leaves
        something in it (_born)."""
        self.browser = self.site.browser(self._sid()) or Browser()

    def _born(self):
        """The cookie of a browser that began to hold something in this request, for its answer."""
        sid = self.browser and self.site.attach(self.browser)
        return [('Set-Cookie', f'{self.site.cookie()}={sid}; HttpOnly; SameSite=Strict; Path=/')] if sid else []

    def _scan(self, force=False):
        """What the wallet read last, read again when it is older than 30 seconds. A page asked with GET does not
        wait for that reading: it shows what it has at once and asks for itself again with ?fresh=1 (_html), which
        reads the chain and shows what is new. So a click answers at once, whatever the chain server takes."""
        last = self.w.last
        if force or not last:
            return self.w.scan()
        if time.time() - last['at'] > 30 or last.get('behind'):     # behind: an address was given since
            if not getattr(self, 'lazy', False):
                return self.w.scan()
            self.stale = True
        return last

    def _open(self):
        """The one wallet this browser has open, if any: its network is the page's."""
        got = self.site.wallet(self.browser)
        self.w = got and got[1]
        if got:
            self.app = self.site.apps[got[0]]

    def _pick(self):
        """The preferences of the request, from its cookies: language, unit and network."""
        c = self._cookies()
        pref = {k: c[k].value for k in (LANG_COOKIE, NET_COOKIE, UNIT_COOKIE) if k in c}
        set_lang(pref[LANG_COOKIE] if pref.get(LANG_COOKIE) in LANGS else self.site.lang)
        set_unit(pref.get(UNIT_COOKIE))
        self.app = self.site.apps.get(pref.get(NET_COOKIE)) or self.site.apps[self.site.default]

    def _send(self, code, body, ctype='text/html; charset=utf-8', extra=()):
        data = body.encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Content-Security-Policy', CSP)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        for k, v in (*extra, *self._born()):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, where, extra=()):
        self.send_response(303)
        self.send_header('Location', where)
        self.send_header('Content-Length', '0')
        for k, v in (*extra, *self._born()):
            self.send_header(k, v)
        self.end_headers()

    def _html(self, code, title, inner, head=''):
        if getattr(self, 'stale', False):   # shown from memory: the same page again, read from the chain
            sep = '&' if '?' in self.path else '?'
            head += f'<meta http-equiv="refresh" content="0;url={e(self.path + sep)}fresh=1">'
        self._send(code, f'<!doctype html><html lang="{lang()}"><head><meta charset="utf-8"><title>{e(title)}</title>{head}'
                         f'<meta name="viewport" content="width=device-width,initial-scale=1">'
                         f'<link rel="stylesheet" href="/style.css"></head><body><div class="wrap">{inner}</div></body></html>')

    def _page(self, title, body, code=200, back=True, head=''):
        real = self.app.network not in TEST_NETWORKS
        w = getattr(self, 'w', None)
        fp = f'<span class="fp" title="{e(t(FINGERPRINT))}">{e(w.fingerprint)}</span>' if w else ''
        top = (f'<header><a class="brand" href="/">{e(t("PQSB wallet"))}</a>{fp}'
               f'<a class="net{" real" if real else ""}" href="/preferences" title="{e(t("Network"))}">{e(self.app.network)}</a>'
               f'<a class="prefs" href="/preferences">{e(t("Preferences"))}</a></header>'
               + (f'<p class="real">{e(t(RISK))}</p>' if real else '')        # on every page of mainnet
               + (f'<a class="back" href="/">{e(t("← Home"))}</a>' if back else ''))
        self._html(code, title, top + body, head)

    def _error(self, msg, code=400, more=''):
        self._page(t('Error'), f'<h1>{e(t("Could not do it"))}</h1><p class="note">{e(msg)}</p>{more}', code)

    def _chain_error(self, x):
        """The chain source failed: say so, and where it is changed."""
        self._error(str(x), more=f'<p class="mut"><a href="/preferences#chain">'
                                 f'{e(t("Where it reads the chain is changed in Preferences."))}</a></p>')

    def _form(self):
        n = int(self.headers.get('Content-Length', 0) or 0)
        if not 0 <= n <= 20_000:            # a negative length would read until the connection closes
            raise WalletError('form too large')
        f = urllib.parse.parse_qs(self.rfile.read(n).decode(), keep_blank_values=True)
        return {k: v[0] for k, v in f.items()}

    def _csrf(self):
        """What every form carries: the form token, and the network of the page it is on (the network cookie may have
        changed since, in another tab)."""
        return (f'<input type="hidden" name="csrf" value="{e(self.site.csrf)}">'
                f'<input type="hidden" name="page_net" value="{e(self.app.network)}">')

    @staticmethod
    def _empty(text):
        return f'<div class="item"><span></span><span class="mut">{e(text)}</span></div>'

    # ------------------------------------------------------------ requests
    def do_GET(self):
        self.browser = None
        if not self._host_ok():
            return self._send(421, 'wrong host', 'text/plain')
        u = urllib.parse.urlsplit(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        if u.path == '/style.css':
            return self._send(200, CSS, 'text/css; charset=utf-8')
        self._pick()
        self._browser()
        self._open()
        self.lazy, self.stale = 'fresh' not in q, False
        try:
            with self.app.lock:
                p = u.path.rstrip('/') or '/'
                if p == '/opening' and self.w is not None:
                    return self.page_opening(q.get('done'))
                if p == '/preferences':
                    return self.page_prefs(q.get('done'))
                if self.w is None:              # no wallet open in this browser: make one, or open one with its words
                    if p == '/':
                        return self.page_start(q.get('done'))
                    if p == '/open':
                        return self.page_open()
                    if p == '/new':
                        return self.page_new(q.get('step') == '2')
                    return self._redirect('/')
                if p in ('/new', '/open'):
                    return self._redirect('/')
                if p == '/':
                    return self.page_home(q.get('done'))
                if p == '/receive':
                    return self.page_receive(v=int(q['v']) if q.get('v', '').isdigit() else None, new='new' in q)
                if p == '/send':
                    if q.get('v', '').isdigit():
                        return self.page_send_form(int(q['v']), [('', '')], '')
                    return self.page_send_pick()
                if p == '/vaults':
                    return self.page_vaults(q.get('show', 'balance'), q.get('done'))
                if p == '/history':
                    return self.page_history(q.get('kind', 'all'), int(q['vault']) if q.get('vault', '').isdigit() else None)
                if p.startswith('/vault/') and p[7:].isdigit():
                    return self.page_vault(int(p[7:]), q.get('done'))
                if p.startswith('/lock/') and p[6:].isdigit():
                    return self.page_lock(int(p[6:]))
            self._send(404, 'not found', 'text/plain')
        except ChainError as x:
            self._chain_error(x)
        except (WalletError, ValueError) as x:
            self._error(str(x))
        except (TimeoutError, ConnectionError):        # the browser went silent or away: no one to answer
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self._error(t('internal error: see the service log'), 500)

    def do_POST(self):
        self.browser = None
        if not self._host_ok():
            return self._send(421, 'wrong host', 'text/plain')
        origin = self.headers.get('Origin')
        if origin and origin not in ['http://' + h for h in self.site.hosts]:
            return self._send(403, 'wrong origin', 'text/plain')
        self._pick()
        self._browser()
        self._open()
        try:
            f = self._form()
            if not same(f.get('csrf', ''), self.site.csrf):
                return self._send(403, 'bad form token', 'text/plain')
            p = self.path.split('?')[0].strip('/').split('/')
            if p != ['preferences'] and f.get('page_net') != self.app.network:
                was = f.get('page_net') if f.get('page_net') in self.site.apps else t('another network')
                return self._error(t('That page was of {was}, and the wallet is now on {now}: nothing was done. Open the '
                                     'page again.', was=was, now=self.app.network))
            if p == ['preferences']:
                return self.post_prefs(f)
            if not self.app.lock.acquire(timeout=1):
                now = self.app.signing.get(self.w.check) if self.w else None
                if now is not None:         # a second click while its own spend is being signed: wait for that one
                    return self.page_signing(now)
                return self._error(t('the wallet is busy (signing?): try again in a while'))
            try:
                w = self.w
                if w is None:
                    if p == ['open']:
                        return self.post_open(f)
                    if p == ['new']:
                        return self.post_new(f)
                    if p == ['new', 'other']:
                        self.browser.pending = None
                        return self._redirect('/new')
                    return self._redirect('/')
                if p == ['close']:                  # close the wallet: this browser forgets everything
                    waiting = [] if f.get('sure') == 'yes' else self._unconfirmed()
                    if waiting:                     # spends that closing would forget: say so first
                        return self.page_close(waiting)
                    self.site.forget(self.browser)
                    return self._redirect('/?done=closed')
                if p == ['rescan']:
                    if f.get('deep') == '1':
                        w.scan(deep=True)
                        return self._redirect('/vaults?show=all&done=deep')
                    self._scan(force=True)
                    return self._redirect('/')
                if p == ['receive', 'new']:
                    try:
                        i, _ = w.receive(new=True)
                    except Unpaid as x:
                        return self.page_receive(unpaid=x.n)
                    if w.last:
                        w.last['behind'] = True     # the lists show the new vault the next time they are asked
                    return self._redirect(f'/receive?v={i}&new=1')      # the page of the address just made
                if len(p) >= 2 and p[0] == 'send' and p[1].isdigit():
                    i = int(p[1])
                    if len(p) == 3 and p[2] == 'sign':          # only the plan the summary showed (its plan_id),
                        if not self._three_ok(f):                                 # and three of the words
                            return self.page_review(i, self._rows(f), f.get('rate', ''),
                                                    w.plan(i, self._pays(f), self._rate(f), f.get('coin') or None),
                                                    t('A word is not the right one: nothing was signed.'))
                        self.app.signing[w.check] = i           # until this request ends (the lock's finally)
                        w.spend(i, self._pays(f), self._rate(f), expect=f.get('plan', ''),
                                high_fee_ok=f.get('high_fee') == 'yes', coin=f.get('coin') or None,
                                left_ok=f.get('left_ok') == 'yes')
                        self.browser.ask = None
                        w.last = None
                        if f.get('then') != 'send':             # Only sign: sent later, or from a node of one's own
                            return self._redirect(f'/vault/{i}?done=signed')
                        try:                                    # Sign and send: the spend is saved already
                            w.broadcast(i)
                        except (ChainError, WalletError) as x:
                            return self.page_vault(i, 'unsent', why=str(x))
                        w.last = None
                        return self._redirect(f'/vault/{i}?done=broadcast')
                    return self.post_send(i, f)
                if len(p) == 3 and p[0] == 'vault' and p[1].isdigit() and p[2] == 'broadcast':
                    w.broadcast(int(p[1]))
                    w.last = None
                    return self._redirect(f'/vault/{p[1]}?done=broadcast')
            finally:
                if self.w is not None:
                    self.app.signing.pop(self.w.check, None)
                self.app.lock.release()
            self._send(404, 'not found', 'text/plain')
        except Dropped:
            self._redirect('/?done=dropped')
        except ChainError as x:
            self._chain_error(x)
        except (WalletError, ValueError) as x:
            self._error(str(x))
        except (TimeoutError, ConnectionError):        # a form that never arrives whole, or a browser gone
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self._error(t('internal error: see the service log'), 500)

    # ------------------------------------------------------------ preferences
    def page_prefs(self, done=None, error=None, typed=None, picked=None):
        """picked: the App whose network is ticked (the page's, unless a form that was refused ticked another)."""
        def pick(name, current, items):     # items: (value, name shown, what it is)
            return ''.join(f'<label class="pick"><input type="radio" name="{name}" value="{e(v)}"'
                           f'{" checked" if v == current else ""}><span class="t">{e(shown)}</span>'
                           f'<span class="d">{e(about)}</span></label>' for v, shown, about in items)
        picked = picked or self.app
        nets = ''.join(f'<div class="step"><label class="pick"><input type="radio" name="net" value="{e(a.network)}"'
                       f'{" checked" if a is picked else ""}><span class="t">{e(a.network)}</span>'
                       f'<span class="d">{e(t(ABOUT_NET[a.network]))}</span></label>'
                       f'<div class="sub">{self._chain_form(a, typed or {})}</div></div>'
                       for a in sorted(self.site.apps.values(), key=lambda a: NET_ORDER.index(a.network) if a.network in NET_ORDER else 9))
        only = ('' if len(self.site.apps) > 1 else
                f'<p class="hint">{e(t("This server offers only {net}: PQSBW_NETWORKS says which networks it offers.", net=self.app.network))}</p>')
        langs = pick('lang', lang(), [(k, v, '') for k, v in LANGS.items()])
        units = pick('unit', unit_code(), [('sats', 'sats', t('whole numbers: 100,000,000 make a bitcoin')),
                                           ('btc', 'BTC', t('bitcoins, with 8 decimals'))])
        note = f'<p class="note">{e(error)}</p>' if error else ''
        close = (f'<h2>{e(t("Wallet"))}</h2>'
                 f'<form method="post" action="/close">{self._csrf()}<button class="btn sec wide">{e(t("Close the wallet"))}</button></form>'
                 f'<p class="hint">{e(t("This browser forgets everything. To come back, type the 12 words, or make a new wallet."))}</p>'
                 if self.w else '')
        body = (f'<h1>{e(t("Preferences"))}</h1>{note}'
                f'<form method="post" action="/preferences">{self._csrf()}'
                f'<h2>{e(t("Language"))}</h2>{langs}'
                f'<h2>{e(t("Unit"))}</h2>{units}<p class="hint">{e(t("Fees are always in sat/vB."))}</p>'
                f'<button class="btn wide">{e(t("Save"))}</button></form>'
                f'<form method="post" action="/preferences">{self._csrf()}'
                f'<h2 id="chain">{e(t("Network and chain server"))}</h2>'
                f'<p class="mut">{e(t("Pick the network and, under it, where its chain is read from. The same words open another wallet on each network."))}'
                f' {e(t("Changing the network closes the wallet.") if self.w else t("Changing the network goes back to the first page."))}</p>'
                f'{nets}{only}'
                f'<button class="btn wide">{e(t("Connect"))}</button></form>'
                f'{close}<p class="hint">pqsb-wallet {e(VERSION)}</p>')
        self._page(t('Preferences'), body)

    def _source_note(self):
        """Said where words are typed and before signing, when the chain is not read from the config's source but
        from one picked in Preferences (by anyone who could open this page): which, and whether it is believed alone."""
        a = self.app
        if not chain.own_settings(a.dir).get('chain'):
            return ''
        alone = not [s for s in chain.witnesses(a.node, a.network) if s not in chain.sources(a.node)]
        return (f'<p class="note">{e(t("Not the default: it reads the {net} chain from {where}, as picked in Preferences.", net=a.network, where=a.node.describe()))}'
                + (e(t(' Before signing, the wallet asks nobody else about the coin.')) if alone else '') + '</p>')

    def _chain_form(self, a, typed):
        """Where the network of a reads the chain, and the fields to change it (when the page may), for the one form
        of Preferences: each field's name ends with the network, as only the ticked network's are read."""
        n = a.network
        head = f'<p class="mut">{e(t("It reads the {net} chain from {where}.", net=n, where=a.node.describe()))}</p>'
        asked = [s for s in chain.witnesses(a.node, n) if s not in chain.sources(a.node)]
        if asked:
            head += (f'<p class="mut">{e(t("A server alone could make up a coin: before signing, the wallet also asks {who} about it.", who=t(" and ").join(chain.public_url(s.url) for s in asked)))}</p>')
        elif isinstance(a.node, chain.Esplora):
            head += f'<p class="mut">{e(t("Marked as your own server: the wallet believes it alone.") if a.node.mine else t("This network has no default server to ask too: the wallet believes this one alone."))}</p>'
        if not a.default:
            return head
        own = chain.own_settings(a.dir)
        mine = {k[:-len(n) - 1]: v for k, v in typed.items() if k.endswith('_' + n)}     # what was typed for this network
        pick = mine or own
        kind = pick.get('chain') or 'default'
        try:
            default = a.default().describe()
        except ChainError as x:
            default = str(x)

        def step(name, v, on, shown, about, under=''):
            """A choice, and what it asks next: shown only once it is ticked (style.css, .step)."""
            return (f'<div class="step"><label class="pick"><input type="radio" name="{name}_{n}" value="{e(v)}"'
                    f'{" checked" if on else ""}><span class="t">{e(shown)}</span><span class="d">{e(about)}</span></label>'
                    + (f'<div class="sub">{under}</div>' if under else '') + '</div>')

        def field(name, label, kind_='text', value=''):
            return (f'<label class="f">{e(label)}</label><input type="{kind_}" name="{name}_{n}" value="{e(value)}" '
                    f'autocomplete="off" spellcheck="false">')
        public = [u for u in (DEFAULT_ESPLORA.get(n), *BACKUP_ESPLORA.get(n, ())) if u]
        url = pick.get('esplora') or ''
        which = pick.get('esplora_pick') or (url if url in public else 'other' if url else (public[:1] or ['other'])[0])
        another = ('<div class="card">' + field('esplora', t('Esplora server'), 'url', '' if which in public else url)
                   + (f'<label class="agree"><input type="checkbox" name="esplora_mine_{n}" value="yes"'
                      f'{" checked" if pick.get("esplora_mine") in (True, "yes") and which not in public else ""}> '
                      f'{e(t("This Esplora server is my own: believe it alone. Otherwise, before signing, the wallet also asks the default servers about the coin."))}</label>'
                      if public else '') + '</div>')
        seen = f'<p class="hint">{e(t("A public server sees the addresses of your vaults and your IP address, and you trust it for what it says is on the chain. Your own node shows nothing to anyone."))}</p>'
        esplora = (''.join(step('esplora_pick', u, which == u, urllib.parse.urlsplit(u).hostname, u) for u in public)
                   + step('esplora_pick', 'other', which not in public, t('Another server'), t('its address, or one of your own'), another)
                   if public else another) + seen
        node = ('<div class="card">' + field('rpc', t('Bitcoin Core: address'), 'url', pick.get('rpc', ''))
                + field('rpc_user', t('Bitcoin Core: user'), 'text', pick.get('rpc_user', ''))
                + field('rpc_password', t('Bitcoin Core: password'), 'password') + '</div>')
        return (head
                + step('chain', 'default', kind == 'default', t('The default'), default)
                + (step('chain', 'esplora', kind == 'esplora', t('An Esplora server'), t('mempool.space, Blockstream or one of your own; nothing to download'), esplora)
                   if public or kind == 'esplora' else '')     # not offered where no public server knows the chain (regtest)
                + step('chain', 'bitcoind', kind == 'bitcoind', t('Your own Bitcoin Core node'), t('with -blockfilterindex=1, and a user and password (rpcauth)'), node)
                + f'<p class="hint">{e(t("It is the server of this page, for every wallet of {net}: whoever can open this page can change it.", net=n))}</p>')

    def _chain_asked(self, a, f):
        """What the form asks of the chain server of a's network: None if it is the one a has already (so saving a
        language connects to nothing), a text if it is refused, else (its settings, or None for the default; the
        source, which answered and is on that network)."""
        n = a.network
        kind, now = f.get(f'chain_{n}'), chain.own_settings(a.dir)
        was = now.get('chain') or 'default'
        if not a.default or kind not in ('default', 'esplora', 'bitcoind'):
            return None
        url = re.compile(r'https?://[^\s<>"]+')
        plain = t('Over plain http:// only a server on this machine, on your own network or on Tor (.onion) is read: anyone in between could change what it says. Use https://.')
        if kind == 'esplora':
            public = [u for u in (DEFAULT_ESPLORA.get(n), *BACKUP_ESPLORA.get(n, ())) if u]
            if f.get(f'esplora_pick_{n}') in public:            # one of the network's public servers, ticked: never one's own
                own = {'chain': 'esplora', 'esplora': f[f'esplora_pick_{n}'], 'esplora_mine': False}
            else:                                               # another one, typed
                own = {'chain': 'esplora', 'esplora': f.get(f'esplora_{n}', '').strip(),
                       'esplora_mine': f.get(f'esplora_mine_{n}') == 'yes'}
            if was == kind and own['esplora'] == now.get('esplora') and own['esplora_mine'] == bool(now.get('esplora_mine')):
                return None
            if not url.fullmatch(own['esplora']):
                return t('The Esplora server is an address that starts with https:// (or http://).')
            if not own['esplora'].startswith('https://') and not chain.plain_ok(own['esplora']):
                return plain
        elif kind == 'bitcoind':
            own = {'chain': 'bitcoind', 'rpc': f.get(f'rpc_{n}', '').strip(), 'rpc_user': f.get(f'rpc_user_{n}', '').strip(),
                   'rpc_password': f.get(f'rpc_password_{n}', '')}
            if was == kind and not own['rpc_password'] and (own['rpc'], own['rpc_user']) == (now.get('rpc'), now.get('rpc_user')):
                return None                 # the password is never written back to the page: blank keeps the one it has
            if not url.fullmatch(own['rpc']) or not own['rpc_user'] or not own['rpc_password']:
                return t('Your node needs its address (http://...), a user and a password.')
            if not own['rpc'].startswith('https://') and not chain.plain_ok(own['rpc']):
                return plain
        elif was == 'default':
            return None
        else:
            own = None
        try:
            node = chain.source(n, **own) if own else a.default()
            node.tip()
            on = chain.network_of(node)
        except ChainError as x:
            return t('Could not connect, so nothing changed: {why}', why=str(x))
        if on != n:                         # a mainnet server named for signet, say: its answers would be of no use
            return t('That server is on {on}, not on {net}, so nothing changed.', on=on or t('another chain'), net=n)
        return own, node

    def post_prefs(self, f):
        """Either form of Preferences: the language and the unit (Save), or the network and its chain server
        (Connect); what a form does not send stays as it is. A chain server that
        does not answer changes nothing at all. A source that answers is kept in its network's config.json, which wins
        over the config; the default takes that file away. Another network closes the wallet. Saved, it goes home (the
        first page, with no wallet open), which says so."""
        a = self.site.apps.get(f.get('net')) or self.app
        asked = self._chain_asked(a, f)
        if isinstance(asked, str):
            return self.page_prefs(error=asked, picked=a, typed={k: v for k, v in f.items() if not k.startswith('rpc_password')})
        if asked:
            own, node = asked
            if not a.lock.acquire(timeout=1):
                return self._error(t('the wallet is busy (signing?): try again in a while'))
            try:
                path = os.path.join(a.dir, 'config.json')
                if own:
                    os.makedirs(a.dir, mode=0o700, exist_ok=True)
                    write_private(path, json.dumps(own) + '\n')
                elif os.path.exists(path):
                    os.remove(path)
                a.use(node)
            finally:
                a.lock.release()
        keep = [(name, f.get(field)) for name, field, ok in ((LANG_COOKIE, 'lang', LANGS), (UNIT_COOKIE, 'unit', UNITS),
                                                             (NET_COOKIE, 'net', self.site.apps)) if f.get(field) in ok]
        moved = f.get('net') in self.site.apps and f['net'] != self.app.network
        closed = moved and self.w is not None
        if moved:                           # one wallet a browser: another network closes it
            self.site.forget(self.browser)
        self._redirect('/?done=closed' if closed else '/?done=chain' if asked else '/?done=saved',      # always home, or the first page
                       [('Set-Cookie', f'{k}={v}{KEEP}') for k, v in keep])

    # ------------------------------------------------------------ no wallet open: open one with its words, or make one
    def _words(self, phrase):
        return '<ol class="words">' + ''.join(f'<li><span>{k + 1}</span>{e(wd)}</li>' for k, wd in enumerate(phrase.split())) + '</ol>'

    def _ask(self, which, error=None):
        err = f'<p class="note">{e(error)}</p>' if error else ''
        return err + '<div class="card ask">' + ''.join(
            f'<div><label class="f">{e(t("Word {n}", n=k + 1))}</label><input type="text" name="p{k}" autocomplete="off" '
            f'autocapitalize="none" spellcheck="false" required></div>' for k in which) + '</div>'

    def _risk(self):
        """On mainnet, a box to tick before a wallet is made or opened: the browser asks for it, and so do post_new and post_open."""
        if self.app.network in TEST_NETWORKS:
            return ''
        return (f'<label class="agree"><input type="checkbox" name="risk" value="yes" required><span>'
                f'{e(t("I understand: this wallet has not been audited, and I can lose what I put in it."))}'
                f'</span></label>')

    def _risk_ok(self, f):
        return self.app.network in TEST_NETWORKS or f.get('risk') == 'yes'

    @staticmethod
    def _typed_ok(f, phrase, which):
        words = phrase.split()
        return all(bip39.normalize(f.get(f'p{k}', '')) == words[k] for k in which)

    @staticmethod
    def _typed(f, which):
        """The words typed in the boxes of _ask, by position."""
        return {k: f.get(f'p{k}', '') for k in which}

    def _three(self, keep=False):
        """The three words the form to sign asks back: new each time it is shown, the same after a word typed wrong
        (new ones would help whoever knows a few of the words)."""
        if not keep or not self.browser.ask:
            self.browser.ask = three()
        return self.browser.ask

    def _three_ok(self, f):
        """Whether f has the three words the form to sign asked, at the places it chose. False if it asked none. Typed
        wrong, they count: Dropped once MISSES in a row closed the wallet."""
        which = self.browser.ask
        if not which:
            return False
        ok = self.w.check_words(self._typed(f, which))
        if self.site.missed(self.browser, not ok):
            raise Dropped
        return ok

    def page_new(self, check=False, error=None):
        a, got = self.app, self.browser.pending
        if not got or got[0] != a.network or time.time() - got[3] > NEW_WORDS_FOR:
            got = self.browser.pending = (a.network, bip39.new_phrase(), three(), time.time(),
                                          a.node.tip() if a.from_block() else 0)
            check = False
        _, phrase, which, _, birth = got
        if check:
            body = (f'<h1>{e(t("New wallet"))}</h1>'
                    f'<p class="mut">{t("<b>2. Check that you have them.</b> Type these three of the words you wrote down.")}</p>'
                    f'<form method="post" action="/new">{self._csrf()}{self._ask(which, error)}{self._risk()}'
                    f'<button class="btn wide">{e(t("Create the wallet"))}</button></form>'
                    f'<a class="btn sec wide" href="/new">{e(t("See the words again"))}</a>')
            return self._page(t('New wallet'), body)
        body = (f'<h1>{e(t("New wallet"))}</h1><p class="mut">'
                f'{t("<b>1. Write down the 12 words</b> by hand, in order, and keep them away from the computer. Whoever has them has the money, and without them it cannot be recovered.")} '
                f'{e(t("This server does not keep them: you will type them to open the wallet."))}</p>'
                f'{self._words(phrase)}'
                f'<div class="card fpcard"><div class="k">{e(t("Fingerprint of this wallet"))}</div>'
                f'<div class="v mono">{e(fingerprint(bip39.seed(phrase)))}</div>'
                f'<p class="hint">{e(t("Write it down next to the words. It is no secret. Every time you open the wallet it shows at the top: if you see another one, a word was typed wrong."))}</p></div>'
                + (f'<p class="mut">{e(t("Write down too the block it starts at, {h}. Typing it when you open the wallet makes reading the chain faster; without it, the wallet still opens.", h=count(birth)))}</p>'
                   if a.from_block() else '') +
                f'<p class="note">'
                f'{e(t("It is a test network, but practise as if it were real.") if a.network in TEST_NETWORKS else t("This is real bitcoin: whoever has these words has the money."))}</p>'
                f'<a class="btn wide" href="/new?step=2">{e(t("I have written them down"))}</a>'
                f'<form method="post" action="/new/other">{self._csrf()}<button class="btn sec wide">{e(t("Other words"))}'
                f'</button></form>')
        self._page(t('New wallet'), body)

    def post_new(self, f):
        a = self.app
        got = self.browser.pending
        if not got or got[0] != a.network or time.time() - got[3] > NEW_WORDS_FOR:
            return self._redirect('/new')
        _, phrase, which, _, birth = got
        if not self._risk_ok(f):
            return self.page_new(True, t('Tick the box first: this wallet has not been audited.'))
        if not self._typed_ok(f, phrase, which):
            return self.page_new(True, t('A word is not the right one. Look at them again.'))
        self.site.keep(self.browser, a.network, a.open(phrase, birth))       # the new words go: the wallet holds them
        self._redirect('/opening?done=new')

    def _syncing(self):
        sync = self.app.syncing()
        return (f'<p class="note">{e(t("The node is still syncing: block {h} of {all}. Wait for it before you open a wallet.", h=count(sync[0]), all=count(sync[1])))}</p>'
                if sync else '')

    def _unconfirmed(self):
        """The vaults with a spend signed and not confirmed, as (index, sent or not): closing forgets them. With the
        chain out of reach, those signed since the wallet opened."""
        try:
            return [(v['index'], not v['unsent']) for v in (self.w.last or self._scan())['vaults']     # no new reading:
                    if v['unsent'] or v['outgoing']]                                                    # Close answers at once
        except ChainError:
            return [(i, bool(r.get('broadcast'))) for i, r in sorted(self.w._records().items()) if r and not r.get('recovered')]

    def page_signing(self, i):
        """Sign was clicked again while vault i is being signed: nothing is signed twice. This page goes by itself to
        the vault's, which answers once the signing (and the sending) is over, and says how it ended."""
        body = (f'<h1>{e(t("Signing vault {i}…", i=i))}</h1>{READING}'
                f'<p class="note ok">{e(t("Your spend is being signed: once is enough. It takes a few seconds, sometimes a minute. This page moves on by itself when it is done."))}</p>'
                f'<a class="btn sec wide" href="/vault/{i}?done=wait">{e(t("See how it went"))}</a>')
        self._page(t('Signing'), body, back=False, head=f'<meta http-equiv="refresh" content="1;url=/vault/{i}?done=wait">')

    def page_close(self, waiting):
        """Close was asked with spends signed and not confirmed: what closing forgets, and a second button."""
        rows = ''.join(f'<a class="item" href="/vault/{i}"><span class="ic wait">{_SVG.format(ICON["send"])}</span>'
                       f'<span class="t">Vault {i}</span><span class="amt r"></span>'
                       f'<span class="d">{e(t("sent, waiting in the mempool") if sent else t("signed, not sent"))}</span></a>'
                       for i, sent in waiting)
        what = plural(len(waiting), '{n} spend is not confirmed yet', '{n} spends are not confirmed yet')
        body = (f'<h1>{e(t("Before you close"))}</h1><p class="note">{e(what)}. '
                f'{e(t("This wallet keeps nothing: closed, it forgets them. One that confirms shows again when you open the wallet. One that never does is gone, and its vault will look as if it had never been spent: signing it again, with another spend, would be a second signature."))}</p>'
                f'<div class="list">{rows}</div>'
                f'<p class="mut">{e(t("To be safe, open each one and copy its transaction in hex: with it, the same spend can be sent again, from any node."))}</p>'
                f'<a class="btn wide" href="/">{e(t("Back to the wallet"))}</a>'
                f'<form method="post" action="/close">{self._csrf()}<input type="hidden" name="sure" value="yes">'
                f'<button class="btn sec wide">{e(t("Close anyway"))}</button></form>')
        self._page(t('Close'), body)

    def _saved(self, done):
        """What home, or the first page, says after Preferences was saved."""
        return {'saved': t('Preferences saved.'),
                'chain': t('Connected: it reads the chain from {where}.', where=self.app.node.describe())}.get(done)

    def page_start(self, done=None):
        """No wallet open: two big buttons, make a new one or open one with its 12 words."""
        saved = self._saved(done)
        note = {'closed': f'<p class="note ok">{e(t("Wallet closed: this browser forgot everything."))}</p>',
                'saved': f'<p class="note ok">{e(saved)}</p>', 'chain': f'<p class="note ok">{e(saved)}</p>',
                'dropped': f'<p class="note">{e(t("Words typed wrong {n} times in a row: the wallet was closed. To open it again, type its 12 words.", n=MISSES))}</p>'
                }.get(done, '') + self._syncing()
        body = (f'<h1>{e(t("Welcome to the PQSB wallet"))}</h1>'
                f'<p class="mut">{e(t("A simple Bitcoin wallet, protected against quantum computers."))}</p>{note}'
                f'<div class="big">'
                f'<a class="main" href="/new"><span class="ico">+</span><span class="lbl">{e(t("Create a new wallet"))}</span>'
                f'<span class="sub">{e(t("12 new words to write down"))}</span></a>'
                f'<a href="/open"><span class="ico">↺</span><span class="lbl">{e(t("Open a wallet"))}</span>'
                f'<span class="sub">{e(t("with your 12 words"))}</span></a></div>')
        self._page(t('PQSB wallet'), body, back=False)

    def page_open(self, error=None, words='', birth=None):
        a = self.app
        first, tip = (a.first_block(), a.node.tip()) if a.from_block() else (0, 0)
        note = self._syncing()
        hint = (t('This node is pruned: it only keeps the blocks from {first} on. A wallet with money received earlier '
                  'would need an unpruned node.', first=count(first)) if first else t('From block 0 it reads everything.'))
        err = f'<p class="note">{e(error)}</p>' if error else ''
        body = (f'<h1>{e(t("Open a wallet"))}</h1>{note}{self._source_note()}<p class="mut">'
                f'{e(t("Type your 12 words, by hand. The wallet is read from the chain, and this server keeps nothing of it: it forgets it when you close it, or after 30 minutes unused."))}</p>{err}'
                f'<form method="post" action="/open">{self._csrf()}<div class="card">'
                f'<label class="f">{e(t("The 12 words"))}</label><textarea class="words-in" name="words" autocomplete="off" '
                f'autocapitalize="none" spellcheck="false" required>{e(words)}</textarea>'
                + (f'<label class="f">{e(t("First block to read"))}</label>'
                   f'<input type="number" name="block" value="{e(first if birth is None else birth)}" min="{e(first)}" max="{e(tip)}" step="1">'
                   f'<p class="hint">{e(hint)} {e(t("If you know the block of when you made it, put it in: reading will be faster."))}</p>'
                   if a.from_block() else '') + '</div>'
                f'{self._risk()}<button class="btn wide once">{e(t("Open"))}</button></form>')
        self._page(t('Open a wallet'), body)

    def post_open(self, f):
        a, words, birth = self.app, f.get('words', ''), f.get('block', '').strip()
        if not self._risk_ok(f):
            return self.page_open(error=t('Tick the box first: this wallet has not been audited.'), words=words, birth=birth)
        try:
            phrase = bip39.check(words)
        except ValueError as x:
            return self.page_open(error=bip39_error(x), words=words, birth=birth)
        if not a.from_block():              # a server that sends an address's whole history: no block to read from
            birth, first, tip = '', 0, 0    # and nothing to ask it yet
        else:
            first, tip = a.first_block(), a.node.tip()
        birth = birth or str(first)
        if not birth.isdigit() or not first <= int(birth) <= tip:
            return self.page_open(error=t('the first block must be a number between {a} and {b}', a=count(first),
                                          b=count(tip)), words=words, birth=birth)
        self.site.keep(self.browser, a.network, a.open(phrase, int(birth)))
        self._redirect('/opening')

    def page_opening(self, done=None):
        """Shown at once after the words are taken, while the home page reads the wallet from the chain for the first
        time (some ten seconds from a public server): it goes there by itself."""
        if self.w.last:                     # read already: nothing to wait for
            return self._redirect('/' + (f'?done={urllib.parse.quote(done)}' if done else ''))
        to = '/?fresh=1' + (f'&done={urllib.parse.quote(done)}' if done else '')
        body = (f'<h1>{e(t("Opening your wallet…"))}</h1>{READING}'
                f'<p class="note ok">{e(t("Your wallet is being read from the chain: nothing of it was kept here. It takes some ten seconds. This page moves on by itself when it is done."))}</p>')
        self._page(t('Opening'), body, back=False, head=f'<meta http-equiv="refresh" content="0;url={e(to)}">')

    # ------------------------------------------------------------ home
    def page_home(self, done=None):
        s = self._scan()
        tot = s['total']
        msg = {'new': t('Wallet created. You can receive now.')}.get(done) or self._saved(done)
        notes = f'<p class="note ok">{e(msg)}</p>' if msg else ''
        notes += ''.join(f'<p class="note">Vault <a href="/vault/{v["index"]}">{v["index"]}</a>: {status(v["status"])} '
                         f'{e(status_why(v["status"]))}</p>' for v in s['vaults'] if v['status'] in WARN)
        if tot['signed']:
            what = e(plural(tot['signed'], '{n} signed spend', '{n} signed spends'))
            notes += '<p class="note">' + t('{what} not sent: see the <a href="/history">history</a>.', what=what) + '</p>'
        inc_sub = t('{x} of it is change', x=amount(tot['incoming_change'])) if tot['incoming_change'] else t('not confirmed')
        out_n = sum(1 for v in s['vaults'] if v['outgoing'])
        out_sub = plural(out_n, '{n} spend in the mempool', '{n} spends in the mempool') if out_n else t('nothing in the mempool')
        ready = sum(1 for v in s['vaults'] if v['spendable'])
        sync = self.app.syncing()
        if sync:
            notes += f'<p class="note">{e(t("The node is still syncing (block {h} of {all}): the balances may be behind.", h=count(sync[0]), all=count(sync[1])))}</p>'
        read_at = time.strftime('%H:%M:%S', time.localtime(s['at']))
        if not s['history'] and done != 'new':
            notes += ('<p class="note">' + t('This wallet has never received anything. If you expected money here, a word may be wrong: is <b class="mono">{fp}</b> the fingerprint you wrote down?', fp=e(self.w.fingerprint)) + '</p>')
        stuck = (f'<div class="s"><a href="/vaults">{e(t("{x} of it cannot be spent", x=amount(tot["stuck"])))}</a></div>'
                 if tot['stuck'] else '')
        body = (f'<div class="hero"><div class="k">{e(t("Confirmed balance"))}</div><div class="v">{amount_n(tot["confirmed"])}<small>{unit()}</small></div>{stuck}</div>'
                f'<div class="stats">'
                f'<div class="stat"><div class="k">{e(t("Incoming now"))}</div><div class="v">{amount_n(tot["incoming"])}</div><div class="s">{e(inc_sub)}</div></div>'
                f'<div class="stat"><div class="k">{e(t("Outgoing now"))}</div><div class="v">{amount_n(tot["outgoing"])}</div><div class="s">{e(out_sub)}</div></div>'
                f'<div class="stat"><div class="k">{e(t("Vaults with a balance"))}</div><div class="v">{tot["with_balance"]}</div>'
                f'<div class="s">{e(t("{x} among them all", x=amount(tot["balance"])))}</div></div></div>'
                f'{notes}'
                f'<div class="big">'
                f'<a class="main" href="/receive"><span class="ico">↓</span><span class="lbl">{e(t("Receive"))}</span>'
                f'<span class="sub">{e(t("the address of an empty vault"))}</span></a>'
                f'<a class="main" href="/send"><span class="ico">↑</span><span class="lbl">{e(t("Send"))}</span>'
                f'<span class="sub">{e(plural(ready, "{n} vault ready", "{n} vaults ready"))}</span></a>'
                f'<a href="/vaults"><span class="ico">▦</span><span class="lbl">Vaults</span>'
                f'<span class="sub">{e(plural(len(s["vaults"]), "{n} vault given", "{n} vaults given"))}</span></a>'
                f'<a href="/history"><span class="ico">≡</span><span class="lbl">{e(t("History"))}</span>'
                f'<span class="sub">{e(plural(len(s["history"]), "{n} movement", "{n} movements"))}</span></a></div>'
                f'<div class="foot"><span>{e(t("Block {h}, read at {time}", h=count(s["tip"]), time=read_at))}</span>'
                f'<form method="post" action="/rescan">{self._csrf()}<button class="btn sec small once">{e(t("Read the chain again"))}</button>'
                f'<button class="btn sec small" formaction="/close">{e(t("Close"))}</button></form></div>')
        self._page(t('PQSB wallet'), body, back=False)

    # ------------------------------------------------------------ receive
    def page_receive(self, unpaid=None, v=None, new=False):
        """unpaid: New address was refused, as that many addresses given last are not paid yet. A GET only shows: an
        address given and still free, or a button to give one (a browser that loads links ahead must hand out none).
        v: the vault to show, if it is ready to receive still (given, empty, nothing on the way, never signed); else
        the first that is. new: it was made just now."""
        w = self.w
        got = None
        if v is not None and v < w.issued and w.vault(v)['status'] == 'waiting':
            got = v, w.address(v)
        else:
            new = False
        got = got or w.receive(peek=True)
        if got is None and unpaid:          # no new one, and those given and empty are kept for spends not sent
            body = (f'<h1>{e(t("Receive"))}</h1><p class="note">{e(t("There is no new address yet: the last {n} given have not been paid, and the empty ones are kept for spends signed and not sent (their change, or a payment to them). Send those spends, or wait until one of the addresses is paid.", n=unpaid))}</p>')
            return self._page(t('Receive'), body)
        if got is None:
            text = (t('No address given yet. Ask for one.') if not w.issued else
                    t('Every address given so far has been paid or used. Ask for a new one.'))
            body = (f'<h1>{e(t("Receive"))}</h1><p class="mut">{e(text)}</p>'
                    f'<form method="post" action="/receive/new">{self._csrf()}<button class="btn wide once">{e(t("New address"))}</button></form>')
            return self._page(t('Receive'), body)
        i, addr = got
        qr = f'<div class="qr">{qr_svg(addr)}</div>' if qrcode else ''
        cost = w.spend_cost(i) if w.network not in TEST_NETWORKS else None    # what a spend takes, in real money
        cost = (f'<p class="note">{e(t("Spending this vault will cost about {fee} at today’s {rate} sat/vB ({vb} vB): receive well above that, or the fee takes most of it.", fee=amount(cost[2]), rate=num(round(cost[1], 1)), vb=count(cost[0])))}</p>'
                if cost else '')
        others = [o['index'] for o in (w.last or {}).get('vaults', []) if o['status'] == 'waiting' and o['index'] != i]
        # The vault's number next to the title, always. An address made just now comes in with a move, a green frame
        # and a label, so that it cannot be taken for the one the page showed before.
        body = (f'<h1>{e(t("Receive"))}<span class="st st-protected">Vault {i}</span></h1>'
                + (f'<p class="note ok big">{e(t("New address made: vault {i}. Copy it below.", i=i))}</p>' if new else '')
                + '<p class="mut">'
                + t('Pay to this address from your wallet. It is <a href="/vault/{i}">vault {i}</a>: empty, with nothing on '
                    'the way and never signed.', i=i) + '</p>'
                + (f'<div class="fresh"><span class="newtag">{e(t("New"))}</span>' if new else '<div>') +
                f'{qr}<p class="addr">{e(grouped(addr))}</p>'
                f'<input class="copy" type="text" readonly value="{e(addr)}" aria-label="{e(t("address to copy"))}"></div>'
                f'<p class="note">{e(t("One address, one payment. A vault can be spent only once and only with one coin: if you expect another, ask for a new address."))}</p>{cost}')
        if unpaid:
            body += (f'<p class="note">{e(t("There is no new address yet: the last {n} given have not been paid. A wallet restored from its words looks only {gap} vaults past the last one used, and it would not find a payment further on. Give this one, or wait until one of them is paid.", n=unpaid, gap=GAP))}</p>')
        else:
            body += f'<form method="post" action="/receive/new">{self._csrf()}<button class="btn sec once">{e(t("New address"))}</button></form>'
        if others:                          # the other addresses given and still free, as the wallet read them last
            body += ('<p class="mut">' + e(t('Other addresses ready to receive:')) + ' '
                     + ', '.join(f'<a href="/receive?v={o}">vault {o}</a>' for o in others) + '</p>')
        self._page(t('Receive'), body)

    # ------------------------------------------------------------ send
    def page_send_pick(self):
        self.lazy = False             # a choice is made on this page: it does not load itself again under it
        s = self._scan()
        ready = sorted((v for v in s['vaults'] if v['spendable']), key=lambda v: -v['spendable'])
        other = [v for v in s['vaults'] if v['balance'] and not v['spendable']]
        def about(v):                       # a vault paid more than once says so here: only one payment leaves it
            if v['status'] != 'repeated':
                return f'<span class="d mono">{e(short_addr(v["address"]))}</span>'
            return f'<span class="d">{e(t("paid {n} times: only one payment can be spent, {x} stay", n=len(v["coins"]), x=amount(v["balance"] - v["spendable"])))}</span>'
        picks = ''.join(f'<label class="pick"><input type="radio" name="v" value="{v["index"]}" required{" checked" if k == 0 else ""}>'
                        f'<span class="t">Vault {v["index"]}{status(v["status"]) if v["status"] == "repeated" else ""}</span>'
                        f'<span class="amt">{amount_n(v["spendable"])}</span>{about(v)}</label>' for k, v in enumerate(ready))
        offs = ''.join(f'<div class="pick off"><span></span><span class="t">Vault {v["index"]} {status(v["status"])}</span>'
                       f'<span class="amt">{amount_n(v["balance"])}</span><span class="d">{e(status_why(v["status"]))}</span></div>'
                       for v in other)
        offs = f'<h2>{e(t("Cannot be spent now"))}</h2>{offs}' if offs else ''
        if not ready:
            return self._page(t('Send'), f'<h1>{e(t("Send"))}</h1><p class="note">'
                                         f'{e(t("No vault ready: it takes a vault with a confirmed payment."))}</p>{offs}')
        body = (f'<h1>{e(t("Send"))}</h1><p class="mut">'
                f'{t("<b>1. Pick the vault.</b> It is spent whole: what you do not send comes back as change to a new vault.")}</p>'
                f'<form method="get" action="/send">{picks}<button class="btn wide">{e(t("Continue"))}</button></form>{offs}')
        self._page(t('Send'), body)

    @staticmethod
    def _rows(f):
        """The addresses and amounts of a send form, the amounts in the unit of this request: a form written in the
        other one (the unit was changed meanwhile) has them turned into it."""
        n = min(max(int(f.get('n', '1') or 1), 1), MAX_ROWS)
        was = f.get('unit') if f.get('unit') in UNITS else unit_code()
        rows = []
        for k in range(n):
            to, amt = f.get(f'to{k}', '').strip(), f.get(f'amt{k}', '').strip()
            v = parse_amount(amt, was) if amt and was != unit_code() else None
            rows.append((to, amount_input(v) if v is not None else amt))
        return rows

    def _pays(self, f):
        pays = []
        for to, amt in self._rows(f):
            if not to and not amt:
                continue
            v = parse_amount(amt, unit_code()) if amt else None
            if amt and not v:
                raise WalletError(t('the amount «{amt}» is not a whole number of sats', amt=amt) if unit_code() == 'sats'
                                  else t('the amount «{amt}» is not an amount in BTC (up to 8 decimals)', amt=amt))
            pays.append((to, v))
        return pays

    @staticmethod
    def _rate(f):
        r = f.get('rate', '').strip().replace(',', '.')
        if not r:
            return None
        try:
            v = float(r)
        except ValueError:
            v = float('nan')
        if not math.isfinite(v):
            raise WalletError(t('the fee rate «{r}» is not a number of sat/vB', r=f.get('rate', '').strip()))
        return v

    def post_send(self, i, f):
        rows, act, rate, coin = self._rows(f), f.get('action', 'check'), f.get('rate', ''), f.get('coin') or None
        if act == 'add':
            return self.page_send_form(i, rows + [('', '')], rate, coin=coin)
        if act.startswith('remove'):
            k = int(act[6:]) if act[6:].isdigit() else -1
            return self.page_send_form(i, [r for j, r in enumerate(rows) if j != k] or [('', '')], rate, coin=coin)
        if act == 'edit':
            return self.page_send_form(i, rows, rate, coin=coin)
        try:
            p = self.w.plan(i, self._pays(f), self._rate(f), coin)
        except (WalletError, ValueError) as x:
            return self.page_send_form(i, rows, rate, str(x), coin)
        return self.page_review(i, rows, rate, p)

    def page_send_form(self, i, rows, rate, error=None, coin=None):
        w = self.w
        v = w.vault(i)
        if not v['spendable']:
            raise WalletError(t('vault {i} cannot be spent now: {why}', i=i, why=status_why(v['status'])))
        several = v['status'] == 'repeated'     # paid more than once: its one spend takes one payment, picked here
        ready = sorted((c for c in v['coins'] if c['height'] is not None), key=lambda c: -c['value'])
        if coin not in [coin_id(c) for c in ready]:
            coin = coin_id(ready[0])            # the largest, unless another was picked
        which = ''
        if several:
            def line(c):
                return (f'<label class="pick"><input type="radio" name="coin" value="{e(coin_id(c))}" required{" checked" if coin_id(c) == coin else ""}>'
                        f'<span class="t">{e(t("Payment of {when}", when=short_when(c.get("time"))))}</span><span class="amt">{amount_n(c["value"])}</span>'
                        f'<span class="d">{short(c["txid"])}</span></label>')
            waiting = [c for c in v['coins'] if c['height'] is None]
            which = (f'<h2>{e(t("Which payment to spend"))}</h2>'
                     f'<p class="note">{e(t("This vault was paid {n} times, and a vault can be signed only once: its spend takes one payment. The others stay in the vault for good: this wallet cannot spend them.", n=len(v["coins"])))}</p>'
                     + ''.join(line(c) for c in ready)
                     + (f'<p class="hint">{e(plural(len(waiting), "{n} more payment is not confirmed yet: it cannot be picked.", "{n} more payments are not confirmed yet: they cannot be picked."))}</p>' if waiting else ''))
        est = w.node.fee_rate()
        est = max(1.0, est) if est else None
        if rate in (None, ''):
            rate = round(est, 1) if est else {'regtest': 2.0, 'signet': 1.0}.get(w.network, '')
        said = sorted({round(r, 1) for r in w.estimates()}) if est else []
        hint = (t('The servers do not agree on today’s fee: between {a} and {b} sat/vB. The form starts with {r}.',
                  a=num(said[0]), b=num(said[-1]), r=num(round(est, 1))) if len(said) > 1 else
                t('The node recommends {r} sat/vB.', r=num(round(est, 1))) if est else
                t('The node has no estimate: on {net} 1 sat/vB is enough.', net=w.network) if w.network in TEST_NETWORKS else
                t('The server gives no estimate: write a fee rate (mempool.space shows today’s).'))
        lines = ''
        for k, (to, amt) in enumerate(rows):
            rm = (f'<button class="btn sec small" name="action" value="remove{k}" formnovalidate '
                  f'title="{e(t("remove this address"))}">✕</button>' if len(rows) > 1 else '<span></span>')
            lines += (f'<div class="pay"><div><label>{e(t("Address {n}", n=k + 1))}</label><input type="text" name="to{k}" '
                      f'value="{e(to)}" autocomplete="off" spellcheck="false"></div>'
                      f'<div><label>{e(t("Amount ({unit})", unit=unit()))}</label><input type="text" name="amt{k}" '
                      f'value="{e(amt)}" inputmode="{"numeric" if unit_code() == "sats" else "decimal"}" autocomplete="off" '
                      f'placeholder="{e(t("the rest"))}"></div>{rm}</div>')
        add = (f'<button class="btn sec small" name="action" value="add" formnovalidate>{e(t("+ Add another address"))}</button>'
               if len(rows) < MAX_ROWS else '')
        err = f'<p class="note">{e(error)}</p>' if error else ''
        intro = (t('<b>2. Addresses and amounts.</b> Leave an amount blank for that address to take everything left of '
                   'the payment you pick, with no change.') if several else
                 t('<b>2. Addresses and amounts.</b> The vault holds <b>{x}</b>. Leave an amount blank for that address '
                   'to take everything left, with no change.', x=amount(ready[0]['value'])))
        body = (f'<h1>{e(t("Send from vault {i}", i=i))}</h1><p class="mut">{intro}</p>{err}'
                f'<form method="post" action="/send/{i}">{self._csrf()}<input type="hidden" name="n" value="{len(rows)}">'
                f'<input type="hidden" name="unit" value="{unit_code()}">{which}'
                + (f'<h2>{e(t("Where it goes"))}</h2>' if several else '') +
                f'<div class="card">{lines}{add}</div>'
                f'<div class="card"><label class="f">{e(t("Fee (sat/vB)"))}</label>'
                f'<input type="number" name="rate" value="{e(rate)}" min="1" step="0.1">'
                f'<p class="hint">{e(hint)} {e(t("The spend of a vault is about {n} vB.", n=count(1220)))}</p></div>'
                f'<button class="btn wide" name="action" value="check">{e(t("Check"))}</button></form>')
        self._page(t('Send'), body)

    def page_review(self, i, rows, rate, p, error=None):
        def hidden(r):
            return (f'<input type="hidden" name="n" value="{len(rows)}"><input type="hidden" name="rate" value="{e(r)}">'
                    f'<input type="hidden" name="unit" value="{unit_code()}">'
                    + (f'<input type="hidden" name="coin" value="{e(coin_id(p["coin"]))}">' if p['left'] else '') +
                    ''.join(f'<input type="hidden" name="to{k}" value="{e(to)}"><input type="hidden" name="amt{k}" value="{e(amt)}">'
                            for k, (to, amt) in enumerate(rows)))
        # Sign gets the exact rate of this plan and its fingerprint, so it signs what is shown here; Edit gets the form
        signs = hidden(repr(p['fee_rate'])) + f'<input type="hidden" name="plan" value="{plan_id(p)}">'
        why = {'share': lambda x: t('it is {pct} % of what leaves the wallet', pct=num(round(100 * x))),
               'rate': lambda x: t('it is more than {r} sat/vB', r=num(x)),
               'times': lambda x: t('it is more than {k} times the estimate of the chain source ({r} sat/vB)',
                                    k=HIGH_FEE_TIMES, r=num(round(x, 1)))}
        high = ''
        if p['high_fee']:
            high = (f'<p class="note">{e(t("This fee is high: {why}. A vault cannot be signed again with another fee.", why="; ".join(why[k](x) for k, x in p["high_fee"])))}</p>')
            box = (f'<label class="agree"><input type="checkbox" name="high_fee" value="yes" required><span>'
                   f'{e(t("Yes, I want to pay this fee: {fee}.", fee=amount(p["fee"])))}</span></label>')
        else:
            box = ''
        est = self.w._estimate()            # a fee under today's estimate may never confirm, and nothing is kept
        low = (f'<p class="note">{e(t("This fee is under today’s estimate, {r} sat/vB: the spend may take long to confirm, or never do. This wallet keeps nothing, and a vault cannot be signed again with a higher fee: once signed, copy its transaction in hex from the vault’s page, to send the same spend again if it is dropped.", r=num(round(est, 1))))}</p>'
               if est and p['paid_rate'] < est else '')
        left = ''
        if p['left']:                       # the other payments of the vault: they stay, and it takes a yes
            left = (f'<div class="item"><span class="ic bad">{_SVG.format(ICON["warn"])}</span><span class="t">{e(t("Stays in vault {i}", i=i))}</span>'
                    f'<span class="amt r">{amount_n(p["left"])}</span><span class="d">{e(t("its other payments: they cannot be spent"))}</span></div>')
            box += (f'<label class="agree"><input type="checkbox" name="left_ok" value="yes" required><span>'
                    f'{e(t("I understand that the other {x} of vault {i} stay there and this wallet cannot spend them.", x=amount(p["left"]), i=i))}</span></label>')
        dropped = (f'<p class="note">{e(t("The change, {x}, could not pay for its own spend even at 1 sat/vB: it goes to the fee.", x=amount(p["change_to_fee"])))}</p>'
                   if p['change_to_fee'] else '')
        pays = ''.join(f'<div class="item"><span class="ic out">↑</span><span class="t mono">{e(o["to"])}</span>'
                       f'<span class="amt r">{amount_n(o["amount"])}</span><span class="d">{e(t("payment {n}", n=k + 1))}</span></div>'
                       for k, o in enumerate(p['payments']))
        change = (f'<div class="item"><span class="ic">↺</span><span class="t">{e(t("Change to a new vault"))}</span>'
                  f'<span class="amt r plus">{amount_n(p["change"])}</span><span class="d">{e(t("stays in the wallet, protected"))}</span></div>'
                  if p['change'] else '')
        body = (f'<h1>{e(t("Check the spend"))}</h1><p class="mut">'
                + (t('<b>3. Review it.</b> The payment you picked of vault {i} holds {x}:', i=i, x=amount(p['coin']['value']))
                   if p['left'] else
                   t('<b>3. Review it.</b> Vault {i} holds {x}:', i=i, x=amount(p['coin']['value'])) ) + '</p>'
                f'<div class="list">{pays}{change}'
                f'<div class="item"><span class="ic out">%</span><span class="t">{e(t("Fee"))}</span><span class="amt r">{amount_n(p["fee"])}</span>'
                f'<span class="d">{e(t("{r} sat/vB, up to {n} vB", r=num(p["fee_rate"]), n=count(p["most_vsize"])) if not p["change_to_fee"] else t("{r} sat/vB with the change, {n} vB", r=num(round(p["paid_rate"], 1)), n=count(p["most_vsize"])))}</span></div>{left}</div>'
                f'<div class="hero"><div class="k">{e(t("Leaves the wallet"))}</div><div class="v">{amount_n(p["amount"] + p["fee"])}<small>{unit()}</small></div></div>'
                f'{dropped}{high}{low}{self._source_note()}'
                f'<p class="note">{t("A vault is signed <b>only once</b>. Once signed, this spend is the only one it will have: if you do not send it, the money stays in the vault but you cannot make any other.")}</p>'
                f'<form method="post" action="/send/{i}/sign">{self._csrf()}{signs}'
                f'<p class="mut">{e(t("To sign, type these three of your 12 words."))}</p>{self._ask(self._three(keep=error is not None), error)}{box}'
                f'<button class="btn wide once" name="then" value="send">{e(t("Sign and send ({net})", net=self.app.network))}</button>'
                f'<button class="btn sec wide once" name="then" value="keep">{e(t("Only sign: I will send it later, or from my own node"))}</button></form>'
                f'<form method="post" action="/send/{i}">{self._csrf()}{hidden(rate)}'
                f'<button class="btn sec wide" name="action" value="edit">{e(t("Edit again"))}</button></form>')
        self._page(t('Check'), body)

    # ------------------------------------------------------------ vaults
    def page_vaults(self, show, done=None):
        s = self._scan()
        vs = s['vaults']
        show = show if show in ('balance', 'ready', 'all') else 'balance'
        pick = (vs if show == 'all' else [v for v in vs if v['status'] == 'waiting'] if show == 'ready' else
                [v for v in vs if v['balance'] or v['status'] in ('signed', 'outgoing') + WARN])
        tabs = ''.join(f'<a href="/vaults?show={k}" class="{"on" if k == show else ""}">{e(t(n))}</a>'
                       for k, n in (('balance', 'With a balance'), ('ready', 'Ready to receive'), ('all', 'All')))
        def row(v):
            # Only a vault ready to receive shows its whole address: it is the one to give. A spent one is struck out,
            # as it must never be paid again.
            icon, tone = STATUS_ICON.get(v['status'], ('free', 'dead'))
            a = v['address']
            shown = e(a) if v['status'] == 'waiting' else f'<span class="sh" title="{e(a)}">{e(short_addr(a))}</span>'
            where = f'/receive?v={v["index"]}' if v['status'] == 'waiting' else f'/vault/{v["index"]}'    # its QR
            return (f'<a class="item v-{e(v["status"])}" href="{where}">'
                    f'<span class="ic {tone}">{_SVG.format(ICON[icon])}</span>'
                    f'<span class="t">Vault {v["index"]}{status(v["status"])}</span>'
                    f'<span class="amt r{"" if v["balance"] else " zero"}">{amount_n(v["balance"]) if v["balance"] else "0"} <span class="u">{e(unit())}</span></span>'
                    f'<span class="d mono">{shown}</span></a>')
        items = ''.join(row(v) for v in reversed(pick))
        given = plural(len(vs), '{n} vault given', '{n} vaults given')
        body = (f'<h1>Vaults</h1><p class="mut">{e(t("{given}, {n} with a balance, {x} among them all.", given=given, n=s["total"]["with_balance"], x=amount(s["total"]["balance"])))}</p>'
                f'<div class="tabs">{tabs}</div>'
                f'<div class="list">{items or self._empty(t("No vault ready to receive: ask for an address in Receive") if show == "ready" else t("No vault with a balance"))}</div>'
                f'<p class="foot-note">{e(t("A vault is used once. Give out only the addresses of vaults ready to receive: a spent vault never receives or pays again."))}</p>'
                f'<h2>{e(t("Missing coins?"))}</h2>'
                f'<p class="mut">{e(t("The wallet looks {gap} vaults past the last one used ({deep} after an import). A payment to an address given further on, by an older version that gave more in a row, shows up if it looks further.", gap=GAP, deep=RESTORE_GAP))}</p>'
                f'<form method="post" action="/rescan">{self._csrf()}<input type="hidden" name="deep" value="1">'
                f'<button class="btn sec">{e(t("Look {n} vaults further", n=RESTORE_GAP))}</button></form>')
        if done == 'deep':
            body = f'<p class="note ok">{e(t("Read {n} vaults from the chain.", n=count(s["scanned"])))}</p>' + body
        self._page('Vaults', body)

    def page_vault(self, i, done=None, why=None):
        """why: sending the spend just signed failed, and why. Then the page needs only the record: when the chain
        source is what failed, it shows the spend, its hex and the button to send it, with no movements."""
        w = self.w
        try:
            v = w.vault(i)
        except ChainError:
            if why is None or not w.record(i):
                raise
            v = dict(index=i, address=w.address(i), coins=[], record=w.record(i), status='signed', unread=True)
        rows = ''
        for c in v['coins']:
            where = (t('{n} conf., block {h}', n=c['confirmations'], h=count(c['height'])) if c['height'] is not None
                     else t('in the mempool'))
            rows += (f'<div class="item"><span class="ic">↓</span><span class="t">{e(t("Input"))} {short(c["txid"])}:{c["vout"]}</span>'
                     f'<span class="amt r plus">+{amount_n(c["value"])}</span><span class="d">{short_when(c.get("time"))} {e(where)}</span></div>')
            if c['spent_by']:
                mine = v['record'] and c['spent_by'] == v['record']['txid']
                where = t('block {h}', h=count(c['spent_height'])) if c['spent_height'] is not None else t('in the mempool')
                rows += (f'<div class="item"><span class="ic {"out" if mine else "bad"}">↑</span>'
                         f'<span class="t">{e(t("Output" if mine else "Unknown output"))} {short(c["spent_by"])}</span>'
                         f'<span class="amt r">−{amount_n(c["value"])}</span><span class="d">{short_when(c.get("spent_time"))} {e(where)}</span></div>')
        if done == 'wait':                  # after the page that waited for a signing: say how it ended
            done = 'signed' if v.get('unsent') else 'broadcast' if v['record'] else 'nothing'
        msg = {'signed': t('Spend signed. You can send it now.'),
               'broadcast': t('Spend sent: it is in the mempool now.'),
               'nothing': t('Nothing was signed. Check the spend and sign it again.')}.get(done)
        moves = (self._empty(t('The chain could not be read now, so the movements are not shown.')) if v.get('unread')
                 else rows or self._empty(t('No movements')))
        body = (f'<h1>Vault {i}{status(v["status"])}</h1>' + (f'<p class="note ok">{e(msg)}</p>' if msg else '') +
                (f'<p class="note">{e(t("Spend signed, but it could not be sent: {why}. Send it again below, or from your own node.", why=why))}</p>'
                 if why is not None else '') +
                f'<p class="mut">{e(status_why(v["status"]))}</p><p class="mono">{e(v["address"])}</p>'
                f'<h2>{e(t("Movements"))}</h2><div class="list">{moves}</div>')
        if v['status'] == 'waiting':
            body += f'<a class="btn wide" href="/receive?v={i}">{e(t("Show its QR code to receive"))}</a>'
        if v.get('spendable'):
            body += f'<a class="btn wide" href="/send?v={i}">{e(t("Send from this vault") if v["status"] == "protected" else t("Send one of its payments"))}</a>'
        r = v['record']
        if r:
            pays = ''.join(f'<dt>{e(t("Payments")) if k == 0 else ""}</dt><dd>'
                           + t('{x} to {addr}', x=amount(o['amount']), addr=f'<span class="mono">{e(o["to"])}</span>') + '</dd>'
                           for k, o in enumerate(payments_of(r)))
            chg = (t('{x} to <a href="/vault/{v}">vault {v}</a>', x=amount(r['change']), v=r['change_vault'])
                   if r['change_vault'] is not None else e(t('none')))
            body += (f'<h2>{e(t("Signed spend"))}</h2><div class="card"><dl><dt>{e(t("Transaction"))}</dt><dd class="mono">{e(r["txid"])}</dd>{pays}'
                     f'<dt>{e(t("Fee"))}</dt><dd>{amount(r["fee"])} ({count(r["vsize"])} vB)</dd><dt>{e(t("Change"))}</dt><dd>{chg}</dd>'
                     + (f'<dt>{e(t("Origin"))}</dt><dd>{e(t(ORIGIN.get(r.get("recovered_by"), ORIGIN["change"])))}</dd>' if r.get('recovered') else
                        f'<dt>{e(t("Search"))}</dt><dd>{e(t("{n} tries, {s} s", n=count(r["tries"]), s=num(r["seconds"])))}</dd>') + '</dl></div>')
            if v['status'] == 'signed' or v.get('unsent'):
                body += (f'<p class="note">{t(UNSENT)}</p>'
                         f'<form method="post" action="/vault/{i}/broadcast">{self._csrf()}'
                         f'<button class="btn wide">{e(t("Send it now ({net})", net=w.network))}</button></form>')
            body += (f'<label class="f mt1">{e(t("Transaction in hex (to send it from your own node)"))}</label>'
                     f'<textarea readonly>{e(r["hex"])}</textarea>')
        body += (f'<p class="mut mt2"><a href="/lock/{i}">'
                 f'{e(t("How to recover this vault with the PQSB tools"))}</a></p>')
        self._page(f'Vault {i}', body)

    def page_lock(self, i):
        body = (f'<h1>{e(t("Vault {i} in the PQSB tools", i=i))}</h1><p>'
                + t('The secrets of this vault come from the 12 words and are never shown here. To get its PQSB '
                    '<span class="mono">lock.json</span>, in a terminal where the wallet runs:') + '</p>'
                f'<p class="card mono">python3 -m pqsbw --network {e(self.w.network)} lock-json {i} vault-{i}.json</p>'
                f'<p class="mut">{e(t("It writes it with permissions 600 and does not print it. It includes the signed spend, if there is one, so that the PQSB tools do not sign it again either."))}</p>')
        self._page(f'Lock {i}', body)

    # ------------------------------------------------------------ history
    def page_history(self, kind='all', vault=None):
        """Every transaction of the wallet, newest first and grouped by day, each one a row that opens in place
        (<details>, no JavaScript). Filters: all, sent (spends, and spends this copy did not sign), received; and one
        vault."""
        s = self._scan()
        base = EXPLORER.get(self.app.network)
        kind = kind if kind in ('all', 'sent', 'received') else 'all'
        hist = s['history']
        shown = [h for h in hist if (kind == 'all' or (kind == 'received') == (h['kind'] == 'in'))
                 and (vault is None or h['vault'] == vault)]

        def url(k=kind, v=vault):
            q = [f'kind={k}'] if k != 'all' else []
            q += [f'vault={v}'] if v is not None else []
            return '/history' + ('?' + '&amp;'.join(q) if q else '')
        seg = ''.join(f'<a href="{url(k)}" class="{"on" if k == kind else ""}">{e(t(n))}</a>'
                      for k, n in (('all', 'All'), ('sent', 'Sent'), ('received', 'Received')))
        vs = sorted({h['vault'] for h in hist})
        menu = f'<a href="{url(v=None)}" class="{"on" if vault is None else ""}">{e(t("All vaults"))}</a>' + ''.join(
            f'<a href="{url(v=i)}" class="{"on" if i == vault else ""}">Vault {i}</a>' for i in vs)
        drop = (f'<details class="drop"><summary>{e(t("All vaults")) if vault is None else f"Vault {vault}"}</summary>'
                f'<div class="menu">{menu}</div></details>')
        addr = {v['index']: v['address'] for v in s['vaults']}
        bal, after = 0, {}                  # the wallet's balance after each movement, oldest first; a signed spend
        for h in reversed(hist):            # not yet sent takes nothing out
            if h['state'] != 'signed':
                bal += h['amount']
                after[id(h)] = bal
        rows, day = '', None
        for h in shown:
            d = day_label(h['time'])
            if d != day:
                rows += ('</div>' if day is not None else '') + f'<div class="day">{e(d)}</div><div class="list">'
                day = d
            rows += self._history_row(h, base, addr, after.get(id(h)))
        if day is not None:
            rows += '</div>'
        else:
            rows = f'<div class="list">{self._empty(t("No movements yet") if not hist else t("No movements with this filter"))}</div>'
        body = (f'<div class="hhead"><h1>{e(t("History"))}</h1><div class="seg">{seg}</div>{drop}</div>{rows}'
                f'<p class="foot-note">{e(t("The amount of a sending is what leaves the wallet: the payments and the fee. ↺ is the change, which stays in a new vault. Tap a row to see its details."))}'
                + (f' {e(t("This wallet reads the chain from a source of your own, which sees nothing; a link to mempool.space tells mempool.space which transaction you look at."))}'
                   if base and getattr(self.app.node, 'mine', False) else '') + '</p>')
        self._page(t('History'), body)

    def _history_row(self, h, base, addr, balance=None):
        n = h['confirmations']
        if h['state'] == 'signed':
            state, dot, long = t('signed, not sent'), 'signed', t('Signed, not sent')
        elif h['state'] == 'mempool':
            state, dot, long = t('in the mempool'), 'mempool', t('In the mempool, not confirmed')
        else:
            state, dot = (f'{n}/6 conf.', 'conf') if n < 6 else ('', '')
            long = t('{c}, block {h}', c=plural(n, '{n} confirmation', '{n} confirmations'), h=count(h['height']))
        sub = ' · '.join(x for x in (short_when(h['time'], day=True), state) if x)
        sub = e(sub) + (f'<i class="dot {dot}"></i>' if dot else '')
        v, chip, left = h['vault'], '<span class="nochip"></span>', ''
        if h['kind'] == 'in':
            ic, title = '<span class="ic">↓</span>', t('Received · Vault {v}', v=v)
            left = (f'<span><span class="k">{e(t("Amount:"))}</span> {amount(h["amount"])}</span>'
                    f'<span><span class="k">{e(t("To vault:"))}</span> <a href="/vault/{v}">Vault {v}</a>'
                    f'<span class="to">{e(addr.get(v, ""))}</span></span>')
        elif h['kind'] == 'out':
            ic, title = '<span class="ic out">↑</span>', t('Sent · Vault {v}', v=v)
            pays = h['payments']
            for k, p in enumerate(pays):
                left += (f'<span><span class="k">{e(t("Payment"))}{f" {k + 1}" if len(pays) > 1 else ""}:</span> {amount(p["amount"])}'
                         f'<span class="to">{e(p["to"])}</span></span>')
            rate = f' ({num(h["fee"] / h["vsize"], 1)} sat/vB)' if h.get('vsize') else ''
            left += f'<span><span class="k">{e(t("Fee:"))}</span> {amount(h["fee"])}{rate}</span>'
            if h['change_vault'] is not None:
                chip = f'<span class="chip">↺ {amount_n(h["change"])} → Vault {h["change_vault"]}</span>'
                left += (f'<span><span class="k">{e(t("Change:"))}</span> '
                         + t('{x} to <a href="/vault/{v}">Vault {v}</a>', x=amount(h['change']), v=h['change_vault']) + '</span>')
            else:
                left += f'<span><span class="k">{e(t("Change:"))}</span> {e(t("none, everything was sent"))}</span>'
        else:
            ic, title = '<span class="ic bad">!</span>', t('Unknown output · Vault {v}', v=v)
            left = (f'<span><span class="k">{e(t("Output:"))}</span> {amount(-h["amount"])}</span>'
                    f'<span class="why">{e(status_why("elsewhere"))}.</span>')
        if h['state'] == 'signed':
            link = f'<span><a href="/vault/{v}">{e(t("Send it or copy its hex at vault {v} →", v=v))}</a></span>'
        else:
            link = (f'<span><a href="{e(base + h["txid"])}" target="_blank" rel="noopener noreferrer">{e(t("See it on mempool ↗"))}</a></span>'
                    if base else '') + f'<span><a href="/vault/{v}">{e(t("See vault {v} →", v=v))}</a></span>'
        right = (f'<span><span class="k">TxID:</span> <span class="txid" title="{e(t("one click selects it whole"))}">{e(h["txid"])}</span>'
                 f'</span><span><span class="k">{e(t("State:"))}</span> {e(long)}</span>{link}')
        amt = f'{signed_amount(h["amount"])} {unit()}'
        bal = f'<span class="bal">{e(t("balance {x}", x=amount_n(balance)))}</span>' if balance is not None else ''
        return (f'<details class="hx"><summary>{ic}<span class="hd"><span class="t">{e(title)}</span><span class="sub">{sub}</span></span>'
                f'{chip}<span class="amtc"><span class="amt{" plus" if h["amount"] > 0 else ""}">{amt}</span>{bal}</span>'
                f'<span class="chev">›</span></summary>'
                f'<div class="det"><div>{left}</div><div>{right}</div></div></details>')


def stop_signing(site):
    """What a stop of the page (SIGTERM, SIGHUP) does before it exits: a signing runs in a thread of a request, where
    qsb2 cannot catch the signal itself, so stop its solver here and remove the job files, which hold a vault's
    secrets. Finding the solver needs Linux (/proc); elsewhere the files go at the next start (JobFolder.clean)."""
    kids = set()
    for task in glob.glob('/proc/self/task/*/children'):
        try:
            kids |= {int(p) for p in open(task).read().split()}
        except (OSError, ValueError):
            pass
    for pid in kids:
        try:
            exe = open(f'/proc/{pid}/cmdline', 'rb').read().split(b'\0')[0]
        except OSError:
            continue
        if os.path.basename(exe).startswith(b'search'):        # search_cpu, search_shani_cpu, ...: PQSB's solver
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM)
    for a in site.apps.values():
        a.jobs.stop()
        a.jobs.clean()


LOOPBACK = ('127.0.0.1', 'localhost')


class Server(ThreadingHTTPServer):
    site = None

    def service_actions(self):
        """Between requests (serve_forever, every half second): a wallet unused for WORDS_IDLE forgets its words even
        if no request comes."""
        if self.site:
            self.site.sweep()

    def handle_error(self, request, client_address):
        """A browser that went silent or away is no error: no traceback in the log for it."""
        if isinstance(sys.exc_info()[1], (TimeoutError, ConnectionError)):
            return
        super().handle_error(request, client_address)


def start(wallets, port, listen='127.0.0.1', hosts=None, lang='en', allow_remote=False, jobs=None):
    """All serve does before it answers: the folders and the socket. Returns (site, server).
    wallets: [(network, folder, chain source, the config's source)], the first being the network the page opens on. hosts: the host:port the
    browser writes in its address bar (all others are refused).
    listen: an address other than this machine's own only with allow_remote: the page is plain HTTP, and its cookie
    and the 12 words typed in it would cross the network in clear. jobs: a folder in memory for the solver's job files
    (JobFolder)."""
    if ':' in listen:
        raise SystemExit(f'listen = {listen}: the page listens on IPv4 only (127.0.0.1 by default)')
    if listen not in LOOPBACK and not allow_remote:
        raise SystemExit(f'listen = {listen} would open the page to the network, in plain HTTP: its cookie, and the 12 '
                         f'words typed in it, would cross it in clear. Set PQSBW_ALLOW_REMOTE=1 (allow_remote = true) only '
                         f'if something else keeps it private: a container that publishes the port on 127.0.0.1 only, '
                         f'an SSH tunnel, or a proxy with TLS.')
    for _, d, *_ in wallets:
        os.makedirs(d, mode=0o700, exist_ok=True)
    site = Site([App(d, n, node, default, jobs) for n, d, node, default in wallets], port, hosts=hosts, lang=lang)
    httpd = Server((listen, port), type('Handler', (Handler,), {'site': site}))
    httpd.site = site
    site.port = httpd.server_address[1]
    for a in site.apps.values():
        if a.old:
            print(f'{a.dir} holds the files of a wallet of 0.9.2 or before ({", ".join(a.old)}). This version keeps no '
                  f'wallet and does not read them: its 12 words open it, from the chain. Once its spends are '
                  f'confirmed, they can go' + ('; erase seed.json in any case: it holds the 12 words' if 'seed.json' in a.old
                                              else ''), file=sys.stderr)
    return site, httpd


def serve(wallets, port, listen='127.0.0.1', hosts=None, lang='en', allow_remote=False, jobs=None):
    """The page, until it is stopped (start says what each argument is)."""
    site, httpd = start(wallets, port, listen, hosts, lang, allow_remote, jobs)
    nets = ', '.join(a.network for a in site.apps.values())
    print(f'listening on {listen}:{port} for {nets}: open http://{site.hosts[0]}/', flush=True)

    def stop(*_):
        stop_signing(site)
        raise SystemExit(0)                 # a clean stop, for systemd too
    if os.name == 'posix':
        for name in ('SIGTERM', 'SIGHUP'):
            signal.signal(getattr(signal, name), stop)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        stop_signing(site)
