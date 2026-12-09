"""Where a wallet lives: in memory, and nowhere else. MemoryStore holds what it knows while it is open (how many
addresses it handed out, the spends it signed) and goes with it: nothing of a wallet is written to any disk. The 12
words, the vaults, the balances and the spends all come back from the words and the chain, each time it opens.

What does touch a folder: the solver's job files, which hold a vault's secrets while it signs (JobFolder: a folder of
their own for each signing, in `jobs`, removed after; one in memory, a tmpfs, is best), and write_private, for the
files of the server that are not a wallet (the page's address, the chain server picked in Preferences).

Up to 0.9.2 a wallet lived in a folder (wallet.json, state.json, vaults/<i>.json and, up to 0.8.9, seed.json with the
words). This version reads none of them: once their spends are confirmed they can go (seed.json holds the words).
"""
import contextlib
import fcntl
import json
import os
import stat
import tempfile
import threading
import time

from .errors import WalletError

OLD_FILES = ('wallet.json', 'seed.json', 'state.json', 'vaults')   # a wallet folder of 0.9.2 or before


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


def old_wallet(folder):
    """The files of a wallet folder of 0.9.2 or before in folder, which this version no longer reads: [names]."""
    return [n for n in OLD_FILES if os.path.lexists(os.path.join(folder, n))]


class MemoryStore:
    """What an open wallet knows that the chain does not say: how many addresses it handed out ('issued'), whether
    its first scan is still to take the chain's spends as its own ('adopt'), and the spends it signed, each written
    here before it is shown. In memory: it all goes with the wallet."""
    def __init__(self):
        self._state = dict(issued=0, adopt=True)    # every wallet opens as a restore: its past is on the chain
        self._records = {}
        self._mutex = threading.Lock()
        self._signing = set()

    # ------------------------------------------------------------ the state
    def state(self):
        with self._mutex:
            return dict(self._state)

    def update_state(self, change):
        """change(state), all at once for every thread. Returns what change returns."""
        with self._mutex:
            st = dict(self._state)
            out = change(st)
            self._state = st
            return out

    # ------------------------------------------------------------ the spends
    def record(self, i):
        """The spend of vault i, or None."""
        with self._mutex:
            r = self._records.get(i)
            return json.loads(json.dumps(r)) if r else None

    def records(self):
        with self._mutex:
            return {i: json.loads(json.dumps(r)) for i, r in self._records.items()}

    def add_record(self, i, rec):
        """Write the spend of vault i, once: WalletError if there is one already. A vault is signed once: its record is
        here before anyone sees the spend."""
        with self._mutex:
            if i in self._records:
                raise WalletError(f'vault {i} has a signed spend already')
            self._records[i] = json.loads(json.dumps(rec))

    def update_record(self, i, rec):
        """Write again the spend of vault i, the same spend (it was sent, say)."""
        with self._mutex:
            self._records[i] = json.loads(json.dumps(rec))

    # ------------------------------------------------------------ signing
    @contextlib.contextmanager
    def vault_lock(self, i):
        """Held while vault i signs; WalletError if another signing of this wallet holds it."""
        with self._mutex:
            if i in self._signing:
                raise WalletError('busy: another signing of this wallet holds that vault')
            self._signing.add(i)
        try:
            yield
        finally:
            with self._mutex:
                self._signing.discard(i)


class JobFolder:
    """Where PQSB's solver writes its job files while a vault signs: they hold the vault's secrets. Each signing gets a
    folder of its own, sign-<random>, in `root`, holding the lock of a file in it while it signs, and removed after.
    clean() removes those whose lock is free: a signing that died left them. root: a folder of this user's alone,
    best in memory (a tmpfs), which is then not made here: if it is not there, nothing is signed. made: a folder on
    the disk that is made if need be (the default, in the data folder)."""
    STALE = 60                  # seconds a folder without its lock file is left alone: its signing may be starting

    def __init__(self, root, made=False):
        self.root, self.made = root, made
        self._ours = set()                  # the folders of this process's signings now

    def _checked(self):
        if self.made:
            os.makedirs(self.root, mode=0o700, exist_ok=True)
        try:
            st = os.lstat(self.root)        # not a link, nor a folder another user made or can read: they hold secrets
        except FileNotFoundError:
            raise WalletError(f"{self.root}, the folder for the solver's job files (jobs), is not there: nothing was "
                              "signed") from None
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise WalletError(f"{self.root} is not a folder of this user's alone: the solver's job files, which hold "
                              "a vault's secrets, do not go there. Nothing was signed")
        return self.root

    @contextlib.contextmanager
    def signing(self, i):
        """A folder for one signing of vault i, held while it runs and removed after: yields the path to give the
        solver (it adds .jobs). WalletError, before anything is signed, if the root is not right."""
        d = tempfile.mkdtemp(prefix='sign-', dir=self._checked())
        self._ours.add(d)
        try:
            with lock_file(os.path.join(d, 'lock')):
                yield os.path.join(d, str(i))
        finally:
            self._remove(d)
            self._ours.discard(d)

    @staticmethod
    def _remove(d):
        for top, dirs, names in os.walk(d, topdown=False):
            for n in names:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(os.path.join(top, n))
            for n in dirs:
                with contextlib.suppress(OSError):
                    os.rmdir(os.path.join(top, n))
        with contextlib.suppress(OSError):
            os.rmdir(d)

    def stop(self):
        """Remove the job files of this process's signings: it is stopping (web.stop_signing)."""
        for d in list(self._ours):
            self._remove(d)

    def clean(self):
        """Remove the job files that signings left when their process died. Another process's signing, or this one's,
        holds its lock, and keeps its files."""
        try:
            names = os.listdir(self.root)
        except OSError:                     # not there (yet), or not this user's (signing refuses then)
            return
        for name in names:
            d = os.path.join(self.root, name)
            if not name.startswith('sign-') or not os.path.isdir(d) or os.path.islink(d):
                continue
            lock = os.path.join(d, 'lock')
            if not os.path.exists(lock):
                with contextlib.suppress(OSError):
                    if time.time() - os.lstat(d).st_mtime > self.STALE:
                        self._remove(d)
                continue
            try:
                with lock_file(lock):
                    self._remove(d)
            except (WalletError, OSError):  # being signed now
                pass
