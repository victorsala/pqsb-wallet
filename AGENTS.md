# Working on pqsb-wallet

For anyone changing this code, people and AI agents alike. Read it whole before you change anything; `README.md` is
the user's side and `docs/DERIVATION.md` the one part that can never change.

## What it is

A minimal Bitcoin wallet in which every address is a SegWit PQSB vault (`p2wsh-tags`, level 80, from Espresso
Systems' [PQSB](https://github.com/EspressoSystems/PQSB)). Thousands of vaults come from 12 BIP39 words; balances,
history and the wallet's own spends are read back from the chain each time the words are typed. No wallet is kept
anywhere: it lives in memory while it is open, and is gone when it closes. A web page with no JavaScript, in English and
Catalan, and a command line. Regtest, signet and mainnet; mainnet only after a box that says it is not audited is
ticked.

## Layout

| path | what it does |
|---|---|
| `pqsbw/config.py` | where the files are, which node, how the page is served: environment, then a TOML file, then defaults |
| `pqsbw/bip39.py` | the 12 words, their checksum, the seed |
| `pqsbw/derive.py` | vault `n` from the seed (`docs/DERIVATION.md`); frozen |
| `pqsbw/wallet.py` | vaults, statuses, totals, history, receiving, planning and signing a spend, reading back the spends on the chain |
| `pqsbw/core/store.py` | `MemoryStore`, where an open wallet keeps its state and its spends (in memory, nowhere else); `JobFolder`, the solver's job files of each signing; `old_wallet`, the files of a wallet folder of 0.9.2 or before (not read); `write_private` for any file only its owner may read |
| `pqsbw/core/errors.py` | `WalletError`, what the wallet refuses |
| `pqsbw/chain.py` | where the wallet reads the chain: `Esplora` (the default on signet, with `Failover` to a backup) or `Bitcoind`; `connect()` picks a wallet's |
| `tests/esplora_fake.py` | an Esplora server over the regtest node, so the tests run the wallet against both sources |
| `pqsbw/web.py` | the page: `Site` (port, hosts, the browsers with a wallet open) serves one `App` a network (its node, its job folder and the wallets open on it); a browser has one wallet open at most; `pqsbw/style.css` its only style sheet; `pqsbw/i18n.py` the Catalan of every text, and amounts in sats or BTC |
| `pqsbw/__main__.py` | the command line (`python3 -m pqsbw --help`) |
| `tests/` | `test_derive` (derivation and its frozen vectors), `test_regtest` (the whole wallet), `test_web` (the page), `test_cli` (the command line, with the words through a pipe) |
| `tools/` | `regtest.sh` and `signet.sh`: a node for the wallet, started, stopped and spoken to (`cli`) |
| `docker/` | the container image and a compose file: a signet node and the wallet |

## Tests

```bash
tools/regtest.sh start             # a private regtest node with a faucet wallet
python3 -m tests.test_derive
python3 -m tests.test_regtest      # 1 to 2 minutes: real spends, solved by PQSB's solver
python3 -m tests.test_web
python3 -m tests.test_cli         # the command line, as a script runs it: one real spend
```

The tests make new wallets from new words, with their data in temporary folders, and never touch a page in use. Every change of behaviour gets a
test in `test_regtest` (the wallet) or `test_web` (the page). In the container: `docker compose run --rm wallet test`.

Never use fixed words, BIP39's public test words included, in anything that funds or spends on a chain (a wallet
with the same words would have its vaults spent): new words (`bip39.new_phrase()`).

## Rules for agents

- Never print, log or paste the contents of a `seed.json` (0.8.9 or before), of a `lock.json`,
  nor the words of any wallet, not even a test one. Never ask a user for their words or keys, and never
  write the words anywhere: they live in the memory of what opened the wallet, and nowhere else.
- Never close a wallet someone has open, nor delete the old wallet files (0.9.2 or before) of a folder in use without
  its owner's yes. Try things on a temporary folder, as the tests do.
- If something does not match this guide or a test fails, stop and say so: do not work around it.

## Conventions

- **English in the code**, names and comments included. Every text the page shows is written in English inside
  `t()`, and gets its Catalan in `pqsbw/i18n.py` in the same change. A text with fields uses `{name}` and
  `t(text, name=value)`; numbers go through `sats()` and `num()`, which write them the way each language does.
- **Standard library only**, plus `qrcode` (optional, for the QR) and PQSB's `qsb2`. Ask before adding anything.
- **No JavaScript.** The Content-Security-Policy allows none, and that is a decision, not an omission: rows open with
  `<details>`, menus are lists of links, an id is copied by selecting it with one click (`user-select: all`).
- **The page's defences:** no key to come in (decided at 0.11.0: the first page, 12 words or new ones, is the only
  door; do not add another). A `Browser` is one with a wallet open, or new words being written down: it gets its
  cookie then (`Site.attach`, from `Handler._born`) and ends when it holds neither (`Site._expire`), so Close ends
  it, and there is no logging out. Its cookie (named by port:
  `pqsbw_<port>`) under a name of its own, `pqsbw.localhost`, so that the services opened as 127.0.0.1 or localhost
  do not get it (cookies know no ports: a program on another port under this name would); the Host header
  against the configured hosts, the Origin of every POST, a CSRF field. Any 12 words open a wallet: there is
  none to check them against. A browser has one wallet open at most, and the page is of its network
  (`Handler._open`): picking another network in Preferences closes it. It lives only in the `Browser` that typed its
  words (`Site.keep`; `App.wallets` holds it weakly, so that a new chain server reaches it). It closes after `WORDS_IDLE` unused (`Site._expire`, and
  `Server.service_actions` when no request comes), and on Close, which forgets everything the browser holds
  (`Browser.forget`: the wallet, new words being written down, the three words asked); Python cannot
  overwrite what it frees, so the words leave the process's memory only when it restarts. A spend is signed only with
  three of them typed back (`Handler._three`, `_three_ok`), at the places the server chose; `MISSES` wrong in a row
  and the wallet closes. The chain server (Preferences) is the page's, a network's setting kept in
  `config.json`: whoever can open the page can change it, and signing still asks every server of `chain.witnesses`. `Referrer-Policy: same-origin` is needed: with `no-referrer`
  browsers send `Origin: null` and the forms fail. Everything written into the HTML goes through `e()`. No inline
  `style=` either: the CSP blocks it, so a class in `style.css`.
- **A GET changes nothing.** It shows; a POST (with its CSRF field) acts. One exception: `GET /new` draws the new
  words it shows, which gives the browser its cookie. Receive shows an address already handed
  out, and only "New address" hands one out: a browser that loads links ahead must not use up addresses.
- **The page listens on this machine only** (`web.serve` refuses another `listen` without `allow_remote`): it is
  plain HTTP: its cookie, and the words typed in it, would cross the network in clear.
- **Private files** are written with `write_private` (`pqsbw/core/store.py`: atomic, mode 600), in folders of mode
  700.
- **Nothing from PQSB's explorer.** Espresso's licence leaves `explorer/`, `qsb2/scan.py`, `qsb2/rpc.py` and
  `qsb2/esplora.py` outside the MIT licence, with no licence at all. The wallet must not import, run or ship them.

## Invariants

- **A vault is signed once while the wallet is open, and never once its spend is on the chain.** A second signature
  of the same vault would reveal more of its openings. The spend is kept (`MemoryStore.add_record`, which refuses a
  second) before it is shown, and `plan` and `spend` refuse a vault that has one; `MemoryStore.vault_lock` and
  `Wallet._signs` keep two signings of one vault apart. Every opening adopts the spends already on the chain, the
  mempool included. A spend signed and never seen by the chain is forgotten with the wallet: that is the price of
  keeping nothing, and the user's choice. Two processes (the page and the command line) do not know each other's
  spends until they reach the mempool.
- **Only the plan that was checked is signed.** `spend` makes the plan again under the vault's lock, and refuses one
  whose `plan_id` (coin, outputs, fee, change) is not the one the summary showed, or a high fee without its yes.
- **No new address while the last `GAP - 1` handed out are empty on the chain** (`unpaid`, `Unpaid`): an open
  wallet looks `GAP` vaults past the last one used (`RESTORE_GAP` at its first scan). Receive gives the first vault
  handed out with nothing on the chain: opened again, a wallet gives again the addresses that were never paid. A vault waiting for change counts as empty until its spend is mined.
- **No one server decides a signature.** `Wallet._second_opinion` asks every server of `chain.witnesses` before
  signing (both of a `Failover`; for a single Esplora server not marked `esplora_mine`, the network's default ones
  too) for the coin (`unspent`) and the vault's whole history (exactly that one coin). A spend read from the chain
  becomes a record only if its witness passes the vault's script (`_signed_with_words`). A new chain source
  implements `unspent` and says whether it is one's own (`mine`).
- **The change never lands on a vault of this wallet that a spend pays** (`_paid_vaults`, in `_reserved` and in
  `spend`), and goes to the fee only below the cost of its own spend at `LEAST_RATE`.
- **The solver's job files hold secrets.** Each signing gets a folder of its own (`JobFolder.signing`: `sign-*/`,
  under `jobs`, `PQSBW_JOBS`; else a folder in memory found by `store.memory_folder`; only with none, `jobs/` in the
  network's data folder, with a warning), holds a lock on it while it signs, and removes it after. It also holds a
  lock named after the vault's script, so two processes of one user never sign one vault at once. `JobFolder.clean` removes the folders of dead signings (lock free, or no lock and older
  than `STALE`), when the page starts and on SIGTERM (`web.stop_signing`, which also stops the solver). The root is
  checked (a folder, not a link, this user's alone) before each signing, ahead of any reservation. Keep all of it.
- **PQSB's code is checked before anything runs.** `pqsbw/qsb2.sha256` lists the `qsb2` files the wallet loads, at
  `PQSB_COMMIT` (`pqsbw/__init__.py`); `__main__` refuses a changed one (`qsb2_changed`), except for `doctor`. Moving
  to another PQSB commit means: the Dockerfile's `PQSB_COMMIT`, that constant, the README, and the list made again
  (`cd $PQSB_APP && sha256sum qsb2/<each file listed>`), after the vectors and the tests pass on it.
- **The derivation `pqsb-wallet/v1` never changes.** `tests/vectors.json` freezes it; a change that breaks the
  vectors is a new scheme, not a fix. It does not use BIP32, so other wallets do not see these vaults.
- **Nothing of a wallet on any disk**: not the words, not a check of them, not its state or its spends. Only the
  solver's job files touch one while a vault signs (see above), and `lock-json` writes the file it is asked to. The
  files of a wallet folder of 0.9.2 or before (`wallet.json`, `seed.json`, `state.json`, `vaults/`) are neither read
  nor touched (`store.old_wallet`); the page warns when it starts.
- **One coin per vault.** A vault paid twice shows "Paid twice": its one spend takes one coin, the one picked
  (`plan(..., coin=)`, `spend(..., left_ok=True)`); the others stay there, counted as `stuck`.
- **A fee of at least 1 sat/vB**, even where Bitcoin Core would relay less: a vault cannot be signed again with a
  higher fee.
- **Mainnet is real money, and nothing here is audited.** Every mainnet page says so (`RISK` in `pqsbw/web.py`), and
  a mainnet wallet is made or opened only after its box is ticked (`_risk_ok`, checked by the server, not only by
  the browser). Keep both. Test anything that signs on regtest and signet, never on mainnet.
- **`mainnet` here, `main` in PQSB's code**: `config.qsb2_network()` translates it wherever a network name reaches
  qsb2 (addresses, lock files). The derivation uses `mainnet`, and that is frozen.

## How it works inside

- **Reading the chain:** `history()` waits for the block filter index to reach the tip, and reads again if a block
  arrives meanwhile. Without that, tests fail now and then right after mining.
- **Pruned nodes:** the wallet reads from its birth block, the first block typed when it opens (the node's first one
  if none). It cannot be older than the oldest the node keeps. Only a source with `partial = True` (a node) reads from
  it: an Esplora server is read whole. Before a vault's address is handed out or it is signed, the wallet reads that
  vault from the node's first block (`Wallet._since_ever`), and from then on everything if it finds anything earlier.
- **Opening:** the first scan after the words are typed takes every spend already on the chain as the wallet's own
  (`adopt` in its state until then), because only the words can sign a vault. Later, a spend this copy did not
  sign counts as its own only if it leaves change at a new vault of the wallet; otherwise the vault shows "Spent
  elsewhere".
- **Amounts from Bitcoin Core** are `Decimal`: `int(value * 10**8)` for sats, never floats.
- **Statuses** are English identifiers (`protected`, `signed`, ...); their names and meanings are in `web.STATUS`.
