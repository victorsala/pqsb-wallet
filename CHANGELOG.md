# Changes

## 0.12.15

- Receive: an address made just now comes in with a move, in a green frame labelled "New". The vault's number is
  always next to the title.

## 0.12.14

- "New address" opens the page of the address just made, and says so: before, the page stayed on the address
  it showed and nothing seemed to happen.
- Vaults has a third filter, "Ready to receive". A vault ready to receive leads to its QR code, from the list and
  from its own page; Receive lists the other addresses still free.
- The pages that wait (opening, signing) show the blocks of a chain lit one after another.

## 0.12.13

- A click answers at once. A page shows what the wallet read last and, when that is older than 30 seconds, loads
  itself again read from the chain: before, any click after 30 seconds waited for a whole reading (some three
  seconds from a public server), Close too. Close no longer reads the chain at all.
- After the 12 words, a page says at once that the wallet is being read from the chain (some ten seconds the first
  time) and moves on by itself. The Open and "Read the chain again" buttons dim once clicked.
- The page that asks for the words no longer asks a public server anything before it shows.
- Fixed: since 0.12.7 a mouse click on the two sign buttons could be lost, because the button stopped taking
  clicks the moment it was pressed. A button clicked now only dims.

## 0.12.12

- The README's Docker section is now five numbered steps, a table for the day to day and a list of what to do
  when something goes wrong. The page's language can be set when starting the container: `PQSBW_LANG=ca`.

## 0.12.11

- A third default server on signet and mainnet, mempool.emzy.de, after Blockstream's and mempool.space's.
- A chain server that is down no longer stops a signing: it says nothing either way, so it is left out, as long as
  one server answers. Only what the servers say stops it: a coin one of them does not show confirmed, unspent and
  alone.

## 0.12.10

- Signet reads the chain from Blockstream's server first, as mainnet does, and from mempool.space's when it does
  not answer: mempool.space stops answering a wallet that asks about many addresses at once, and a new install hung
  on its first open.
- The default servers are a queue: a server gets 2 seconds to take the connection, over all the addresses of its
  name, and then the next one is asked; one that did not answer goes last for two minutes. Before, each address of
  a server that was down got the whole timeout, at every call, and the page seemed dead for minutes.

## 0.12.9

- Docker: the image carries the certificate authorities, without which it could not read any `https://` chain
  server. `docker compose ... run --rm wallet test` no longer names a test that is gone. The port is one variable:
  `PQSBW_PORT=8781 docker compose -f docker/compose.yaml up -d`. The README says how to check an install with `doctor`.

## 0.12.8

- The solver's job files, which hold a vault's secrets while it signs, go to a folder in memory by default
  (`$XDG_RUNTIME_DIR` or `/dev/shm`, so in Docker too), not to the data folder. Only a machine with no such folder
  gets them on the disk, with a warning. `PQSBW_JOBS` still names one.
- A chain server picked in Preferences is named where the 12 words are typed and before signing, with whether the
  wallet believes it alone. Plain `http://` is taken only for a server on this machine, on a private network or on
  Tor; elsewhere it takes `https://`. A source on another network opens no wallet.
- The wallet refuses to run on a copy of PQSB whose `qsb2` files are not the ones it was checked with
  (`pqsbw/qsb2.sha256`; `PQSBW_QSB2_ANY=1` to try another). New command `doctor`: PQSB, its solver and verifier, the
  folder in memory and the chain server, each on a line, with no words asked.
- Two processes of one user (the page and a command) no longer sign the same vault at once.

## 0.12.7

- A second click on Sign while that wallet is signing no longer says the wallet is busy: a page says the spend is
  being signed and moves on by itself to the vault, which tells how it went (sent, signed and not sent, or nothing
  signed). The two sign buttons also stop taking mouse clicks once clicked.

## 0.12.6

- Close says first when there are spends signed and not confirmed, which closing forgets: the list, a way back, and
  a second button to close anyway. A spend that never confirms is gone with the wallet, and its vault would look
  unspent.
- The summary before signing warns when the fee is under today's estimate: the spend may never confirm, so copy its
  hex once signed, to send the same spend again.
- When the two servers of the default source do not agree on today's fee, the send form gives the range and starts
  with the first one's.

## 0.12.5

- Preferences lists the networks from play to real: regtest, signet, mainnet.

## 0.12.4

- Preferences in three blocks: the language and the unit, with Save; the network and its chain server, with
  Connect; and, with a wallet open, the wallet, with Close. Save and Connect both go home.

## 0.12.3

- Preferences no longer offers 'An Esplora server' on regtest: it is this machine's own chain, and no public server
  knows it. Signet and mainnet are as they were.

## 0.12.2

- Preferences is a chain of choices: the network; under it, how its chain is read; and only under "An Esplora
  server" its servers (the network's public ones to tick, or another one typed), only under "Your own Bitcoin Core
  node" its address, user and password. A public server ticked is never taken as one's own.
- Save always goes home (the first page, with no wallet open), which says what was saved. A server that does not
  answer stays in Preferences, with the reason.

## 0.12.1

- Preferences is one form with one Save button. Each network has its chain server under it, shown when the network
  is ticked: pick the network, pick its server, save. "Connect" is gone.
- A chain server that does not answer, or is on another network, saves nothing at all. Saving with the server as it
  was connects to nothing.
- Another network goes back to the first page, as before, closing the wallet if one is open.

## 0.12.0

- A fingerprint for each wallet, as `3f9a-12c4`: shown with new words, to write down next to them, and at the top of
  every page of an open wallet (the commands print it too). Any 12 valid words open a wallet, and one word typed wrong
  passes the checksum once in 16: the fingerprint is then another one. A wallet that never received anything says so,
  with its fingerprint. Nothing is kept: it is a hash of the seed.
- A first block typed too late no longer hides a vault's past. An Esplora server is always read whole, and the page
  asks for no first block then. A node of one's own still reads from that block, but a vault is read from the node's
  first block before its address is handed out and before it is signed: if it has anything earlier, the wallet reads
  everything from the first block from then on.
- A vault paid more than once is no longer frozen: its one spend takes one of its coins, the one picked (the largest
  unless another is), with a box to tick, since the others stay in the vault and this wallet cannot spend them.
  `send --coin TXID:VOUT --leave-rest` from the command line.
- Under the confirmed balance, how much of it cannot be spent: those coins, and coins paid to a vault signed already.

## 0.11.1

- An open wallet no longer closes 8 hours after its words were typed: only after 30 minutes unused, on Close, on
  another network, after five wrong tries of the three words, or when the page restarts.
- One word for it on the page: a wallet closes. Five wrong tries say "the wallet was closed", and Preferences says
  that whoever can open the page can change the chain server.
- In the code, a browser with a wallet open is a `Browser` (it was a `Session`); nothing else changes.

## 0.11.0

- No key to come in. The first page, which asks for 12 words or makes new ones, is the only door: the address with a
  token, `web-url.txt`, the `url` command and the page that asked for them are gone. Open `http://pqsbw.localhost:8771`.
- A browser gets its cookie when it opens a wallet (or is shown new words), and the cookie is worth nothing once the
  wallet closes. There is no session beyond the wallet, and none that ends after 12 hours.
- Coming in no longer ends anybody else's wallet: each browser has its own.
- Whoever can open the page can change the chain server in Preferences, as before whoever had a session could: keep
  the page on this machine only, as it is by default.
- A `web-url.txt` left in the data folder by an earlier version is not read: it can go.

## 0.10.2

- The start page welcomes you to the PQSB wallet, in one line, above its two buttons.

## 0.10.1

- With no wallet open, the page starts with two big buttons, as before 0.10.0: "Create a new wallet" and "Open a
  wallet" (with its 12 words, on a page of its own, `/open`).
- The warning about a wallet folder of 0.9.2 or before names `seed.json` only when there is one.

## 0.10.0

- No wallet on the server. Nothing of a wallet is kept on any disk: not the words, not a check of them, not its
  addresses or its spends. Any 12 words open their wallet, which is read from the chain each time, lives in memory
  while it is open and is forgotten when it closes. Nobody can take a place and lock anyone else out: there is none.
- The page has two screens: open a wallet (its 12 words, and its first block if you have it) or make a new one; and
  the wallet, with one "Close" button that forgets everything this browser holds and goes back to the first screen.
  A browser has one wallet open: picking another network in Preferences closes it.
  Lock, Import, Log out, Log out every session and erasing the wallet are gone. Closing keeps the session, so coming
  back takes only the 12 words; a session ends after 12 hours unused or when the server restarts.
- A new wallet shows the block it starts at, to write down with the words: typed when it opens, it reads the chain
  faster.
- Receive gives the first vault that never got anything. With the wallet open, more addresses are the next ones;
  opened again, it gives again those never paid.
- A spend signed is kept while the wallet is open (the vault is not signed twice meanwhile), and every spend on the
  chain, the mempool included, is taken back when it opens. A spend signed and never sent is forgotten when the
  wallet closes.
- Coming in with the address of `web-url.txt` forgets everything before: every other session ends, with the wallet
  it had open. One browser is in at a time.
- The chain server picked in Preferences is the page's, for every wallet of that network, and no longer asks for
  words: anyone with a session can change it.
- The solver's job files: a folder for each signing (`jobs/sign-*` in the network's data folder, or under `jobs`),
  removed after it, and when the page starts or stops if a signing died.
- The command line keeps nothing between commands: `new` (the words and the first block), `receive [--count N]`,
  `send` signs and sends (`--no-send` prints the hex), and a global `--birth`. `init`, `hex` and `broadcast` are gone.
- The files of a wallet folder of 0.9.2 or before are not read, nor touched: the page warns when it starts. The
  wallet comes back from its words. Remove those files once every spend of that wallet is confirmed, and `seed.json`
  in any case.

## 0.9.2

- `jobs` (`PQSBW_JOBS`): a folder in memory (a tmpfs, such as one under `/run`) for the solver's job files, which hold
  a vault's secrets while it signs, so that they never touch a disk. Each wallet gets a folder of its own there, of
  its user alone; nothing is signed if the folder is not there, is a link, or other users can read it. Leftovers are
  removed from both places on opening. Without it, as before: in the wallet's own folder.

## 0.9.1

- Changing where a wallet reads the chain (Preferences) takes the browser that has the wallet open, and three of its
  words, as signing does: a server marked as your own is believed alone. With no wallet, as before.
- Three words typed wrong five times in a row (to sign, to close, to change the chain server): the browser drops the
  wallet and asks for the 12 again. A wallet open in a browser is dropped 8 hours after its words were typed, used or
  not; a new wallet's words not written down in 30 minutes go too.
- The words are said to be dropped, not forgotten: Python cannot overwrite what it frees, so they stay in the memory
  of the page's process until it restarts. The README says so, and says that `seed.json` goes from the disk, not from
  a backup made before.
- A folder with both `wallet.json` and a `seed.json` of other words (an earlier version put back over a folder
  migrated already) is refused, and nothing is erased. Two processes migrating, or writing the same spend record, at
  the same moment: the one that loses gets the usual error, and the disk keeps the first.
- A wallet open in one process, closed and replaced by another meanwhile, writes nothing to the new one.
- A word not in the BIP39 list is named by its place (word 5), not repeated.
- Closing a wallet cut short now always leaves a wallet that adopts its spends from the chain again (`state.json` is
  erased last). A wallet with a BIP39 passphrase (only the Python API of 0.8.9 or before made one) says how to get
  its money out.
- `tests/test_cli.py`: the command line, the words through a pipe, a spend, its hex and its sending. More tests for
  the form token and the origin, the three words (their places, per browser, the count), the words per browser of a
  new wallet, a wallet dropped from memory, the order of a migration, a record written at the same moment by another,
  and the vault lock while signing. A check that a wallet's files hold none of the words no longer fails now and then
  (names like `network` hold BIP39 words).

## 0.9.0

- The 12 words are no longer kept on the disk. `wallet.json` takes the place of `seed.json`: the network, the first
  block to read and a check of the words (a hash of their seed), so that other words are refused.
- The page asks for the 12 words to open a wallet, and holds them in memory for that browser only: another browser
  types them too. It forgets them after 30 minutes unused, on Lock (Home and Preferences), on logging out, on Close
  and when the page restarts, even if no request comes.
- Signing a spend asks for three of the words, as Close does.
- "Show the words" is gone. A wallet of 0.8.9 or before still has its words in `seed.json`: the page shows them once
  more on request, and the first time they are typed right `wallet.json` is written and `seed.json` erased.
- The command line asks for the words (without echo, or as a line from a pipe) in every command that needs a vault;
  `hex` and `broadcast` do not.
- The Python API: `Wallet(folder, source, words)`, `Wallet.opened`, `Wallet.check_words`; `Wallet.phrase()` and the
  BIP39 passphrase of `Wallet.create` are gone (no page or command used the passphrase).
- `tests/wallet_format/0.9.0`, next to `0.8.8`: `test_format` checks that the words of a 0.8.8 folder turn it into
  the 0.9.0 one, byte for byte, and that a 0.9.0 folder is written back the same.

## 0.8.9

- The files of a wallet are read and written in one place, `pqsbw/core/store.py` (`FileStore`): the words, the
  state, the record of each spend (written once, before it is shown), the locks and the solver's job files. Nothing
  changes on the disk.
- `tests/test_format.py`: a regtest wallet folder written by 0.8.8 (`tests/wallet_format`, BIP39's public test
  words) must be read, and written back the same, byte for byte. `test_regtest` checks that new files keep the
  same keys, in the same order.

## 0.8.8

- "Sign and send": when sending fails because the chain source does not answer, the page still says the spend is
  signed and saved, with its hex and the button to send it (it showed only an error).
- A vault of the wallet that a spend signed here pays, even one not sent yet, is not taken as the address of a second
  spend: both would land on it, and a vault paid twice cannot be spent.
- Sessions: opening the address again from a browser ends the session it had; Preferences says how many sessions
  are open and can log them all out. The 12 hours unused count the time the machine sleeps.
- Receive says so when no address was given yet, and when there is no new one and the empty ones are kept for spends
  not sent.
- A connection that stays silent, or a browser that goes away, leaves no traceback in the log. `listen` takes IPv4
  only, and says so for an IPv6 address.
- Tests for Close asking the default servers too and counting the confirmations, for the coin being the only one and
  unspent before signing, for the high-fee boxes looking at the rate paid, for the timeout of a connection, the note
  on mempool.space links and a new token at every start. The fake Esplora server shows a spend in the mempool when
  asked for that address alone.

## 0.8.7

- `tools/regtest.sh` and `tools/signet.sh` take `REGTEST_COOKIE` and `SIGNET_COOKIE`: the node's cookie where its
  service puts it, outside its folder (for a page that runs as a user of its own and reads it through its group).

## 0.8.6

Opening the page:

- The page has a name of its own, `http://pqsbw.localhost:8771`, and by default it refuses any other. A browser sends
  the cookies of 127.0.0.1 or localhost to every port, so to any other local service; those of `pqsbw.localhost`
  not to the services opened as 127.0.0.1 or localhost. Firefox and Chrome know the name; Safari only from macOS 26 (else a line in `/etc/hosts`).
- The token of the address works once. It opens a session, kept in memory, that ends after 12 hours unused, on
  logging out (on the server too, not only in the browser) or when the page restarts. `web-url.txt` then holds the
  next address, and `pqsbw url` makes a new one (the one before stops working).

## 0.8.5

The page:

- "Sign and send" is the main button of a spend: it signs the summary shown and sends it at once. "Only sign" keeps
  it, to send later or from your own node. If sending fails, the spend is saved and the page says why.
- The page refuses to listen anywhere but on this machine (`listen` other than 127.0.0.1 or localhost) unless
  `PQSBW_ALLOW_REMOTE=1` says so on purpose: it is plain HTTP, and its cookie shows the words. The Docker image sets
  it, as its compose file publishes the port on 127.0.0.1 only.
- Receive only shows: with no free address it offers "New address", and hands out none by itself.
- Smaller things: no inline styles (the CSP blocked them), two more headers (Cross-Origin-Opener-Policy and
  Cross-Origin-Resource-Policy), a negative Content-Length refused, a connection that stays silent closed after a
  minute, and a note on History that the mempool.space links tell it which transaction you look at, when the chain
  is read from a source of your own.

## 0.8.4

Safety fixes:

- Close asks every server it asks before signing whether each spend has its confirmations: one server that says a
  spend in the mempool is confirmed is not enough to erase its record. It also removes job files a dead signing
  left, and says that the chain server chosen in Preferences stays.
- A spend signed and not sent no longer makes room for more empty addresses: only a vault paid on the chain breaks
  the row of 19.
- Every Esplora answer in an unexpected form (a list of transactions, the fee estimates) gives a message, not an
  internal error; 0.8.2 covered only some.
- A spend record that cannot be read says that the whole wallet stops, and what to do.
- Stopping the page removes the job files of the vaults it signs, not those of a signing by another process in the
  same folder.
- Tests for every check of the second opinion, of recovered spends and of stopping the page.

## 0.8.3

Safety fixes:

- A single Esplora server chosen in Preferences is no longer believed alone before signing: the network's default
  servers are asked about the coin too. A server of your own can be marked so ("This Esplora server is my own"), and
  is then believed alone, as a node is (`init --esplora-mine`, `esplora_mine` in the configuration).
- Before signing, every server asked must show the vault paid exactly once: a second payment one server hides, or
  has not seen yet, stops the signature.
- The change of a spend never goes to a vault of this wallet that the same spend pays, and a vault a signed spend
  pays is not handed out by Receive.
- Change goes to the fee only when it could not pay for its own spend even at 1 sat/vB (about 1,200 sats); more goes
  to a new vault, whatever the fee rate. The fee thresholds, and the summary, use the rate actually paid.

## 0.8.2

Safety fixes:

- Before signing, every server behind the chain source (the default Esplora server and its backup, both) must show
  the vault's coin confirmed, unspent (the mempool counted) and with its amount; if one does not answer or does not
  agree, nothing is signed. One server that lies or lags behind cannot make a vault spend its one signature.
- A spend read from the chain (after an import, or one made by another copy with the words) is written to the wallet
  only if its signature passes the vault's script: a chain source cannot make up the past of a vault.
- An Esplora answer in a form no Esplora server gives (a block height that is not a number, say) is refused with a
  message, not an internal error; so is a vault file that cannot be read.
- The solver's job files, which hold a vault's secrets while it signs, are removed when the wallet opens if a signing
  died and left them; stopping the page while it signs stops the solver and removes them too.

## 0.8.1

Safety fixes:

- New address gives no new one while the last 19 given in a row are unpaid: a wallet restored from its words looks
  20 vaults past the last one used, and would not find a payment further on. The change of a spend has no limit.
- The first read after an import looks 100 vaults past the last one used, and so does "Look 100 vaults further" on
  Vaults (`scan --deep`), for coins paid to addresses an older version gave further on.
- A high fee takes a tick in a box before signing: above a quarter of what leaves the wallet, ten times the chain
  source's estimate, or 100 sat/vB (`send` asks twice, or takes `--high-fee-ok`).
- Sign signs the spend the summary showed, at its exact fee rate: if the chain or the fee changed meanwhile, it asks
  to check it again.
- Change that would cost more to spend than it holds goes to the fee, and the summary says so.
- A fee rate that is not a number (`inf`, `nan`, words) is refused with a message, not an internal error.

## 0.8.0

Safety fixes:

- Before signing, the wallet checks that the funding transaction the chain source sends is the one it names (its
  txid), and that it pays the vault; otherwise nothing is signed.
- Closing the wallet waits until every spend it signed is confirmed (once on the test networks, six times on
  mainnet), not only sent: a spend that dropped out of the mempool after closing would leave its vault looking
  unspent to a restore.
- A close cut short leaves a wallet that takes the chain's spends as its own again, as after an import.
- A payment to one of the wallet's own vaults that was used already (paid, signed or holding change) is refused: a
  second coin there could not be spent.
- Every form carries the network of its page: one sent after the network changed in another tab does nothing.
- The docs say what the code does: mainnet is offered, a spend is about 1,220 vB, and the folder of `web-url.txt`.

## 0.7.3

- The page of a vault signed and not sent says what happens if you change your mind: the coins stay in the vault,
  safe, but it can make no other spend, as a second signature would reveal more of its secrets.

## 0.7.2

- Each row of the history shows its date next to its time (8 Dec 16:39), and the year when it is not this one.

## 0.7.1

- The list of vaults is easier to read: each row has an icon for its status (a padlock when protected, a crossed
  circle when spent), every amount carries its unit, and only a vault ready to receive shows its whole address. The
  others show it shortened, and a spent one struck out, as it must never be paid again.
- "Waiting" is now "Ready to receive", which says what the vault is for.

## 0.7.0

- Mainnet, to play with real bitcoin. Not audited: put in only what you can afford to lose. Its pages carry a band
  that says so, and a mainnet wallet is made or imported only after ticking a box that says so too.
- On mainnet the chain comes from Blockstream's Esplora server, and mempool.space's when that one does not answer (as
  Felt does); or from your own node.
- Receive says, on mainnet, what spending that vault will cost at today's fee rate.
- The wallet sends a signed spend on every network, through the chain source; its hex is still shown, for your own
  node.
- The derivation takes `mainnet` as its network name (vectors in docs/DERIVATION.md); PQSB's code calls it `main`.
- A server answer of 203 (mempool.space's, now and then) counts as an answer.

## 0.6.1

- A chain server on another network is refused before it is kept: the wallet asks it for block 0, which differs
  between mainnet, testnet, signet and regtest. Before, a mainnet server named for signet was kept, and every page
  then failed.
- The Esplora field offers the network's public servers (no script: an HTML list), and starts with the default one.
- When the chain source fails, the error page links to where it is changed.

## 0.6.0

- No node to download: on signet the wallet reads the chain from an Esplora server, mempool.space by default and
  Blockstream's when that one does not answer. Any Esplora server can be named, or your own Bitcoin Core node
  (`chain`, `esplora`; `PQSBW_CHAIN`, `PQSBW_ESPLORA`). Regtest still reads its own node.
- Preferences shows where each network reads the chain and changes it: a server is checked before it is kept, in the
  wallet folder's `config.json`.
- The compose file runs the wallet alone; `docker/compose.node.yaml` adds a signet node of your own.
- The tests run the whole wallet against an Esplora server too (`tests/esplora_fake.py`, over the regtest node) and
  check it reads the same as the node.

## 0.5.0

- One page for every network of the config (`networks`, `PQSBW_NETWORKS`), on one port: each network keeps its own
  wallet, folder and node. The URL with the token is now in the data folder itself (`$PQSBW_DATA/web-url.txt`).
- Preferences, at the top of every page, in place of the language link and "Close": the network, the language, the
  unit (sats or BTC), logging out of the browser, and the way to close the wallet.
- Amounts in sats or BTC everywhere, the send form included; the wallet still counts in sats, and fees stay in sat/vB.
- A note while the node is still syncing; a clear error when the node has written no cookie yet.

## 0.4.0

- Configuration from the environment or a TOML file (`pqsbw/config.py`): data folder, node, PQSB path, page address,
  hosts and language. No paths of one machine left in the code.
- The page in English and Catalan, with a link at the top to switch (a cookie, no JavaScript). The code, the URLs and
  the statuses in English.
- Regtest and signet only: every other network is refused.
- The derivation `pqsb-wallet/v1` frozen with test vectors (`docs/DERIVATION.md`, `tests/vectors.json`).
- A container image and a compose file (`docker/`): a signet node and the wallet.
- MIT license; `NOTICE` for what comes from Espresso Systems' PQSB.

## 0.3.0

- A new wallet (12 words, three typed back) and importing words from the page; "Close" takes the wallet off the server.
- Restoring takes every spend already on the chain as the wallet's own.
- A new history: grouped by day, filters, rows that open in place, the balance after each movement.

## 0.2.0

- Signet. A new page: totals, big buttons, sending to several addresses, QR codes. Restoring rebuilds spends with change.

## 0.1.0

- Regtest: vaults from 12 words, receiving, balances, one spend per vault, a command line and a first page.
