"""Where a wallet lives. FileStore is one folder, in the format tests/test_format.py fixes: a folder written by an
earlier version (tests/wallet_format/<version>) is read, and written back the same, byte for byte.

Files, in the folder (700), every one written 600:
    wallet.json      the network, the first block to read, and a check of the 12 words (a hash, not the words)
    seed.json        up to 0.8.9 only: the 12 words, in clear. Erased once they are typed right (pqsbw/wallet.py),
                     from this disk: a backup of the folder still holds them
    state.json       how many addresses have been handed out ('issued'); nothing secret
    state.lock       held while state.json changes
    vaults/<i>.json  the spend of vault i, written before it is shown: a vault is signed once, ever
    vaults/<i>.lock  held while vault i signs
    vaults/<i>.jobs/ the solver's job files while vault i signs (they hold its secrets): removed after, and on opening.
                     With `jobs` (FileStore), in a folder of this wallet's own there instead: one in memory, say

The 12 words are not kept: whoever uses the wallet types them. The vaults come back from them, and their coins from
the chain.
"""
import contextlib
import fcntl
import hashlib
import json
import os
import stat
import tempfile

from .errors import WalletError

WALLET, SEED, STATE = 'wallet.json', 'seed.json', 'state.json'


def write_private(path, text, new=False):
    """Write a file only its owner can read, all at once: a crash leaves the old file or the new one, never half.
    new: only if there is none, else WalletError, even when another process wrote it a moment ago (os.link fails)."""
    if new and os.path.lexists(path):
        raise WalletError(f'{path} is already there')
    fd, tmp = tempfile.mkstemp(prefix='.pqsbw-', dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, 'w') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if new:
            try:
                os.link(tmp, path)              # fails if another writer got there first
            except FileExistsError:
                raise WalletError(f'{path} is already there') from None
        else:
            os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)
    fsync_dir(os.path.dirname(path))


def fsync_dir(path):
    """What a folder holds, on the disk: a file written, linked or erased in it stays so after a crash."""
    dfd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


@contextlib.contextmanager
def lock_file(path, wait=False):
    """Hold the lock of path (made 600 if it is not there); with wait, until it is free, else WalletError if it is
    held."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            raise WalletError('busy: another signing or another copy of the wallet holds it') from None
        yield
    finally:
        os.close(fd)


class FileStore:
    def __init__(self, folder, jobs=None):
        """jobs: a folder for the solver's job files, which hold a vault's secrets while it signs: one in memory (a
        tmpfs), so that they never touch a disk. This wallet gets a folder of its own in it. None: the vaults folder."""
        self.path = folder
        self._jobs_root = jobs
        self._jobs = jobs and os.path.join(jobs, '%s-%s' % (os.path.basename(os.path.abspath(folder)),
                                           hashlib.sha256(os.path.realpath(folder).encode()).hexdigest()[:12]))

    def _p(self, *parts):
        return os.path.join(self.path, *parts)

    # ------------------------------------------------------------ the wallet
    def exists(self):
        return os.path.exists(self._p(WALLET)) or os.path.exists(self._p(SEED))

    def public(self):
        """What wallet.json holds (scheme, network, birth, created, check), or None."""
        return read_json(self._p(WALLET))

    def seed(self):
        """What the seed.json of 0.8.9 or before holds (scheme, network, phrase, birth, created), or None."""
        return read_json(self._p(SEED))

    def create(self, public, state):
        """A new wallet: the folder (700) and its vaults folder, wallet.json (never over another wallet) and the first
        state. Refused over the spends of another wallet."""
        os.makedirs(self._p('vaults'), mode=0o700, exist_ok=True)
        os.chmod(self.path, 0o700)
        if any(n.endswith('.json') for n in os.listdir(self._p('vaults'))):
            raise WalletError(f'{self.path}/vaults holds the spends of another wallet')
        if os.path.lexists(self._p(SEED)):
            raise WalletError(f'{self._p(SEED)} is already there')
        write_private(self._p(WALLET), json.dumps(public, indent=1) + '\n', new=True)
        write_private(self._p(STATE), json.dumps(state) + '\n')

    def migrate(self, public):
        """From 0.8.9 or before: wallet.json in the place of seed.json, which is then erased (the words leave this
        disk). A crash between the two leaves both, and the next opening erases seed.json. A wallet.json there already
        (that crash, or another process migrating at the same moment) is kept, if it is of these words."""
        try:
            write_private(self._p(WALLET), json.dumps(public, indent=1) + '\n', new=True)
        except WalletError:
            if (self.public() or {}).get('check') != public['check']:
                raise
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self._p(SEED))
        fsync_dir(self.path)

    # ------------------------------------------------------------ the state
    def state(self):
        return read_json(self._p(STATE), dict(issued=0))

    def update_state(self, change):
        """change(state) under the state's lock; state.json is written again if it changed. Returns what change
        returns."""
        with lock_file(self._p('state.lock'), wait=True):
            st = self.state()
            was = dict(st)
            out = change(st)
            if st != was:
                write_private(self._p(STATE), json.dumps(st) + '\n')
            return out

    # ------------------------------------------------------------ the spends
    def _record_path(self, i):
        return self._p('vaults', f'{i}.json')

    def record(self, i):
        """The spend of vault i, or None. One that cannot be read stops everything: guessing could sign it twice."""
        try:
            return read_json(self._record_path(i))
        except ValueError:                  # written all at once, so only a failing disk does this
            raise WalletError(f'{self._record_path(i)} cannot be read (a damaged disk?): the whole wallet stops here, so '
                              f'that vault {i} is never signed a second time. Fix the disk; or, once every spend of this '
                              f'wallet is confirmed, import the words into a new folder') from None

    def records(self):
        out = {}
        for name in os.listdir(self._p('vaults')):
            if name.endswith('.json') and name[:-5].isdigit():
                out[int(name[:-5])] = self.record(int(name[:-5]))
        return out

    def add_record(self, i, rec):
        """Write the spend of vault i, once: WalletError if there is one already, even one another process wrote a
        moment ago (write_private). A vault is signed once, ever: its record is on the disk before anyone sees the
        spend."""
        write_private(self._record_path(i), json.dumps(rec, indent=1) + '\n', new=True)

    def update_record(self, i, rec):
        """Write again the spend of vault i, the same spend (it was sent, say)."""
        write_private(self._record_path(i), json.dumps(rec, indent=1) + '\n')

    # ------------------------------------------------------------ signing
    def vault_lock(self, i):
        """Held while vault i signs; WalletError if another signing holds it."""
        return lock_file(self._p('vaults', f'{i}.lock'))

    def jobs(self, i):
        """Where PQSB's solver keeps the job files of vault i while it signs (it adds .jobs): in this wallet's folder of
        `jobs`, made if need be, or else in its vaults folder."""
        if not self._jobs:
            return self._p('vaults', str(i))
        if not os.path.isdir(self._jobs_root):
            raise WalletError(f"{self._jobs_root}, the folder for the solver's job files (jobs), is not there: "
                              "nothing was signed")
        try:
            os.mkdir(self._jobs, 0o700)
        except FileExistsError:
            pass
        except OSError as e:
            raise WalletError(f"{self._jobs}, for the solver's job files, could not be made ({e.strerror}): nothing "
                              "was signed") from None
        st = os.lstat(self._jobs)           # not a link, nor a folder another user made or can read: they hold secrets
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise WalletError(f"{self._jobs} is not a folder of this user's alone: the solver's job files, which hold "
                              "a vault's secrets, do not go there. Nothing was signed")
        return os.path.join(self._jobs, str(i))

    def clean_jobs(self, ours=()):
        """Remove the solver's job files that a signing left behind when its process died: they hold the secrets of
        their vault. Only those of vaults no one is signing now (their lock is free), and those of `ours`, the vaults
        this process signs and is stopping. Another process's signing keeps its files. In the vaults folder and in
        this wallet's folder of `jobs` both: a process without `jobs` may have signed there."""
        for root in dict.fromkeys(filter(None, (self._p('vaults'), self._jobs))):
            try:
                names = os.listdir(root)
            except OSError:                 # not there (yet), or not this user's (jobs refuses to sign then)
                continue
            for name in names:
                d = os.path.join(root, name)
                if not name.endswith('.jobs') or not name[:-5].isdigit() or not os.path.isdir(d):
                    continue
                try:
                    with contextlib.nullcontext() if int(name[:-5]) in ours else self.vault_lock(int(name[:-5])):
                        for f in os.scandir(d):
                            if f.name.endswith('.qsbjob') and f.is_file(follow_symlinks=False):
                                with contextlib.suppress(FileNotFoundError):
                                    os.unlink(f.path)
                        with contextlib.suppress(OSError):
                            os.rmdir(d)
                except WalletError:         # being signed now
                    pass

    # ------------------------------------------------------------ the end
    def wipe(self):
        """Every file of the wallet: the spends, then wallet.json, then state.json. A crash before wallet.json goes
        leaves a wallet that opens with its words, and whose state (Wallet.forget marks it) adopts the chain's spends
        again; one after leaves a state.json alone, which no wallet reads and the next one writes over."""
        vaults = self._p('vaults')
        for name in os.listdir(vaults):
            if name.endswith(('.json', '.lock')):
                os.unlink(os.path.join(vaults, name))
        for name in ('state.lock', SEED, WALLET, STATE):
            with contextlib.suppress(FileNotFoundError):
                os.unlink(self._p(name))
        fsync_dir(self.path)
