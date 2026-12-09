# Working on pqsb-wallet

For anyone changing this code, people and AI agents alike. Read it whole before you change anything; `README.md` is
the user's side and `docs/DERIVATION.md` the one part that can never change.

## What it is

A minimal Bitcoin wallet in which every address is a SegWit PQSB vault (`p2wsh-tags`, level 80, from Espresso
Systems' [PQSB](https://github.com/EspressoSystems/PQSB)). Thousands of vaults come from 12 BIP39 words; balances,
history and the wallet's own spends are read back from the chain. A web page with no JavaScript, in English and
Catalan, and a command line. Regtest, signet and mainnet; mainnet only after a box that says it is not audited is
ticked.

## Layout

| path | what it does |
|---|---|
| `pqsbw/config.py` | where the files are, which node, how the page is served: environment, then a TOML file, then defaults |
| `pqsbw/bip39.py` | the 12 words, their checksum, the seed |
| `pqsbw/derive.py` | vault `n` from the seed (`docs/DERIVATION.md`); frozen |
| `pqsbw/wallet.py` | vaults, statuses, totals, history, receiving, planning and signing a spend, restoring, closing |
| `pqsbw/core/store.py` | where a wallet lives: `FileStore`, its folder (`wallet.json` with a check of the words but not the words, the state, a record a spend, the locks, the solver's job files, and the migration from the `seed.json` of 0.8.9), and `write_private` for any file only its owner may read |
| `pqsbw/core/errors.py` | `WalletError`, what the wallet refuses |
| `pqsbw/chain.py` | where the wallet reads the chain: `Esplora` (the default on signet, with `Failover` to a backup) or `Bitcoind`; `connect()` picks a wallet's |
| `tests/esplora_fake.py` | an Esplora server over the regtest node, so the tests run the wallet against both sources |
| `pqsbw/web.py` | the page: `Site` (port, hosts, the token's file, the sessions) serves one `App` a network (its wallet and node); `pqsbw/style.css` its only style sheet; `pqsbw/i18n.py` the Catalan of every text, and amounts in sats or BTC |
| `pqsbw/__main__.py` | the command line (`python3 -m pqsbw --help`) |
| `tests/` | `test_derive` (derivation and its frozen vectors), `test_format` (the files of a wallet folder, against `tests/wallet_format/<version>`, and the migration of 0.8.8), `test_regtest` (the whole wallet), `test_web` (the page), `test_cli` (the command line, with the words through a pipe) |
| `tools/` | `regtest.sh` and `signet.sh`: a node for the wallet, started, stopped and spoken to (`cli`) |
| `docker/` | the container image and a compose file: a signet node and the wallet |

## Tests

```bash
tools/regtest.sh start             # a private regtest node with a faucet wallet
python3 -m tests.test_derive
python3 -m tests.test_format       # no node: wallet folders of 0.8.8 and 0.9.0, read, migrated, written back
python3 -m tests.test_regtest      # 1 to 2 minutes: real spends, solved by PQSB's solver
python3 -m tests.test_web
python3 -m tests.test_cli         # the command line, as a script runs it: one real spend
```

The tests make new wallets in temporary folders and never touch a wallet in use. Every change of behaviour gets a
test in `test_regtest` (the wallet) or `test_web` (the page). In the container: `docker compose run --rm wallet test`.

The files of a wallet folder hold real wallets: their format does not change without a migration and its test.
`tests/wallet_format/<version>` is never edited (a new format gets a new folder), and `test_format` keeps reading
every one. Those folders hold BIP39's public test words: never pay to them, nor use fixed words in anything that funds
or spends on a chain (a wallet with the same words would have its vaults spent); new words (`bip39.new_phrase()`).

## Rules for agents

- Never print, log or paste the contents of a `seed.json` (0.8.9 or before), of a `lock.json`, or of `web-url.txt`
  (its token), nor the words of any wallet, not even a test one (BIP39's public test words of `tests/wallet_format`
  aside). Never ask a user for their words or keys, and never write the words anywhere: they live in the memory of
  what opened the wallet, and nowhere else.
- Never close ("Close the wallet") or delete a wallet that is in use. Try things on a temporary folder, as the tests do.
- If something does not match this guide or a test fails, stop and say so: do not work around it.

## Conventions

- **English in the code**, names and comments included. Every text the page shows is written in English inside
  `t()`, and gets its Catalan in `pqsbw/i18n.py` in the same change. A text with fields uses `{name}` and
  `t(text, name=value)`; numbers go through `sats()` and `num()`, which write them the way each language does.
- **Standard library only**, plus `qrcode` (optional, for the QR) and PQSB's `qsb2`. Ask before adding anything.
- **No JavaScript.** The Content-Security-Policy allows none, and that is a decision, not an omission: rows open with
  `<details>`, menus are lists of links, an id is copied by selecting it with one click (`user-select: all`).
- **The page's defences:** a token in the address that works once and opens a session (`Site.enter`), kept in
  memory, that ends after `SESSION_IDLE` unused, on logging out or on a restart; its cookie (named by port:
  `pqsbw_<port>`) under a name of its own, `pqsbw.localhost`, so that the services opened as 127.0.0.1 or localhost
  do not get it (cookies know no ports: a program on another port under this name would); the Host header
  against the configured hosts, the Origin of every POST, a CSRF field. The 12 words, typed to open a wallet, live only
  in the `Session` that typed them (`Site.keep`): another browser types them too. The session drops them after
  `WORDS_IDLE` unused or `WORDS_MOST` in all (`Site._expire`, and `Server.service_actions` when no request comes), on
  Lock, log out and Close; Python cannot overwrite what it frees, so they leave the process's memory only when it
  restarts. A spend is signed, the chain server changed (Preferences) and the wallet closed only with three of them
  typed back (`Handler._three`, `_three_ok`), at the places the server chose; `MISSES` wrong in a row and the session
  drops the wallet. `Referrer-Policy: same-origin` is needed: with `no-referrer`
  browsers send `Origin: null` and the forms fail. Everything written into the HTML goes through `e()`. No inline
  `style=` either: the CSP blocks it, so a class in `style.css`.
- **A GET changes nothing.** It shows; a POST (with its CSRF field) acts. One exception, on purpose: `GET /?t=…`
  spends the token and opens a session (a link must open the page). Receive shows an address already handed
  out, and only "New address" hands one out: a browser that loads links ahead must not use up addresses.
- **The page listens on this machine only** (`web.serve` refuses another `listen` without `allow_remote`): it is
  plain HTTP: its cookie, and the words typed in it, would cross the network in clear.
- **Private files** are written with `write_private` (`pqsbw/core/store.py`: atomic, mode 600), in folders of mode
  700.
- **Nothing from PQSB's explorer.** Espresso's licence leaves `explorer/`, `qsb2/scan.py`, `qsb2/rpc.py` and
  `qsb2/esplora.py` outside the MIT licence, with no licence at all. The wallet must not import, run or ship them.

## Invariants

- **A vault is spent once.** A second signature of the same vault would reveal more of its openings. The spend is
  written to `vaults/N.json` before it is shown, and `plan` and `spend` refuse a vault that has one.
- **Close is refused while a spend is signed and not settled**: not sent, or sent with fewer confirmations than
  `SETTLED` asks (1 on the test networks, 6 on mainnet), as every server of `chain.witnesses` shows it
  (`_settled_everywhere`). No restore could know such a spend, and the vault would be signed again.
- **Only the plan that was checked is signed.** `spend` makes the plan again under the vault's lock, and refuses one
  whose `plan_id` (coin, outputs, fee, change) is not the one the summary showed, or a high fee without its yes.
- **No new address while the last `GAP - 1` handed out are empty on the chain** (`unpaid`, `Unpaid`): a restore
  looks `GAP` vaults past the last one used. A vault waiting for change counts as empty until its spend is mined.
- **No one server decides a signature.** `Wallet._second_opinion` asks every server of `chain.witnesses` before
  signing (both of a `Failover`; for a single Esplora server not marked `esplora_mine`, the network's default ones
  too) for the coin (`unspent`) and the vault's whole history (exactly that one coin). A spend read from the chain
  becomes a record only if its witness passes the vault's script (`_signed_with_words`). A new chain source
  implements `unspent` and says whether it is one's own (`mine`).
- **The change never lands on a vault of this wallet that a spend pays** (`_paid_vaults`, in `_reserved` and in
  `spend`), and goes to the fee only below the cost of its own spend at `LEAST_RATE`.
- **The solver's job files hold secrets.** qsb2 removes them; `Wallet.clean_jobs` removes those a dead signing left,
  and `web.stop_signing` runs on SIGTERM. Keep both. With `jobs` (`PQSBW_JOBS`, a folder in memory) they go to a
  folder of the wallet's own there, which `FileStore.jobs` makes 700 and checks (not a link, not another user's) before
  each signing, ahead of any reservation; `clean_jobs` looks in both places.
- **The derivation `pqsb-wallet/v1` never changes.** `tests/vectors.json` freezes it; a change that breaks the
  vectors is a new scheme, not a fix. It does not use BIP32, so other wallets do not see these vaults.
- **The words are on no disk.** `wallet.json` holds a check of them (`wallet.words_check`), so that other words are
  refused; without them a `Wallet` reads its files and refuses whatever needs a vault. A folder of 0.8.9 or before is
  migrated the first time its words are typed right (`FileStore.migrate`: `wallet.json`, then `seed.json` erased),
  never when the `seed.json` holds other words than those of a `wallet.json` next to it. What writes to the folder
  (`scan`, `issue`, `spend`) checks first that it still holds the wallet of those words (`Wallet._same_wallet`).
- **One coin per vault.** A vault paid twice shows "Paid twice" and this version does not spend it.
- **A fee of at least 1 sat/vB**, even where Bitcoin Core would relay less: a vault cannot be signed again with a
  higher fee.
- **Mainnet is real money, and nothing here is audited.** Every mainnet page says so (`RISK` in `pqsbw/web.py`), and
  a mainnet wallet is made or imported only after its box is ticked (`_risk_ok`, checked by the server, not only by
  the browser). Keep both. Test anything that signs on regtest and signet, never on mainnet.
- **`mainnet` here, `main` in PQSB's code**: `config.qsb2_network()` translates it wherever a network name reaches
  qsb2 (addresses, lock files). The derivation uses `mainnet`, and that is frozen.

## How it works inside

- **Reading the chain:** `history()` waits for the block filter index to reach the tip, and reads again if a block
  arrives meanwhile. Without that, tests fail now and then right after mining.
- **Pruned nodes:** the wallet reads from its birth block (`birth` in `wallet.json`). On import, the first block cannot
  be older than the oldest the node keeps.
- **Restoring:** the first scan after importing the words takes every spend already on the chain as the wallet's own
  (`adopt` in `state.json` until then), because only the words can sign a vault. Later, a spend this copy did not
  sign counts as its own only if it leaves change at a new vault of the wallet; otherwise the vault shows "Spent
  elsewhere".
- **Amounts from Bitcoin Core** are `Decimal`: `int(value * 10**8)` for sats, never floats.
- **Statuses** are English identifiers (`protected`, `signed`, ...); their names and meanings are in `web.STATUS`.
