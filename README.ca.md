# pqsb-wallet

**Una cartera de Bitcoin 100% post-quàntica, com a experiment.** Cada adreça que dona és un vault SegWit de
[PQSB](https://github.com/EspressoSystems/PQSB), d'Espresso Systems, i tots els diners entren i surten per aquests
vaults: cap adreça normal, ni tan sols per al canvi. A regtest, signet i mainnet.

[English](README.md)

> **No està auditada. Posa-hi només el que et puguis permetre perdre.** Ningú no ha revisat aquest codi, ni el disseny
> i el codi de PQSB en què es basa, i les 12 paraules es guarden en clar en un fitxer de la màquina on corre. Funciona a
> mainnet perquè hi puguis jugar amb bitcoin de veritat: només quantitats petites. Aprèn-la abans a signet, on les
> monedes són gratis.

## Què fa

- **Vaults des de 12 paraules.** Milers de vaults PQSB (`p2wsh-tags`, nivell 80) surten d'una frase BIP39, amb una
  derivació pròpia (`pqsb-wallet/v1`, congelada amb vectors de prova: [docs/DERIVATION.md](docs/DERIVATION.md)).
- **Llegida de la cadena, sense descarregar res.** Els saldos, l'historial i les despeses pròpies es reconstrueixen
  des d'un servidor Esplora (per defecte, mempool.space a signet) o des del teu node Bitcoin Core. Per restaurar-la
  n'hi ha prou amb les paraules.
- **Una despesa per vault.** Un vault PQSB només es pot signar un cop: una despesa paga una o més adreces, i el canvi
  va a un vault nou. La cartera desa la despesa abans de mostrar-la, i no signa mai un vault dos cops.
- **Comprovada abans de desar-la.** Cada despesa passa pel model de l'script de PQSB, per la biblioteca de consens de
  Bitcoin Core i per les regles de relay abans que la cartera la desi.
- **Una pàgina web sense JavaScript**: totals, rebre (amb QR), enviar, tots els vaults, i un historial per dies amb
  filtres i el saldo després de cada moviment. A Preferències es tria la xarxa (regtest, signet, mainnet), l'idioma (català,
  anglès) i la unitat (sats, BTC), i es tanca la sessió. I una línia d'ordres.
- **Les eines de PQSB** poden agafar qualsevol vault: `lock-json` l'escriu en el seu format.

Per dins, un vault és un script P2WSH normal de 2.686 bytes: no cal cap soft fork, i els nodes de Bitcoin en passen i
en validen les despeses tal com són avui. El paper i el codi de PQSB n'expliquen la construcció i la seguretat; al
nivell 80, la seva cota posa la falsificació d'una despesa en unes 2^80 operacions. Signar-ne un vol una cerca de
desenes o centenars de milions de hashos: d'una fracció de segon a uns quants segons en una CPU recent de 8 nuclis
amb les extensions SHA.

## Provar-la amb Docker

```bash
git clone https://github.com/victorsala/pqsb-wallet.git && cd pqsb-wallet
docker compose -f docker/compose.yaml up -d --build
docker compose -f docker/compose.yaml exec wallet pqsbw-entrypoint url
```

L'última ordre escriu l'adreça de la pàgina amb el seu token: obre-la amb un navegador del mateix ordinador. El token
és la clau de la pàgina: no el comparteixis. La pàgina només escolta a `127.0.0.1:8771`. Per veure-la en català,
posa `PQSBW_LANG: ca` a `docker/compose.yaml`, o tria «Català» a Preferències, a dalt de la pàgina.

Llegeix la cadena del servidor Esplora de mempool.space, o sigui que funciona a l'instant i sense descarregar res
(vegeu [D'on llegeix la cadena](#don-llegeix-la-cadena)). Les monedes de signet són gratis: demana'n a una aixeta de
signet i paga-les a l'adreça que et doni la pàgina. Per llegir-la d'un node signet propi, també en un contenidor,
afegeix `-f docker/compose.node.yaml` a cada ordre (el node triga unes hores i ocupa uns 7 GB).

Altres ordres: `docker compose -f docker/compose.yaml run --rm wallet test` passa els tests amb un node regtest
propi; `... exec wallet pqsbw-entrypoint scan` (o `receive`, `show N`...) fa servir la línia d'ordres.

La imatge compila PQSB d'Espresso en un commit fix, amb el solver de CPU i el verificador, i Bitcoin Core 32.1
comprovat amb els hashos publicats. No porta els fitxers de PQSB que la seva llicència exclou (vegeu [NOTICE](NOTICE)).

## Mainnet

Mainnet és bitcoin de veritat. Afegeix-la a les xarxes que ofereix la pàgina (`PQSBW_NETWORKS=signet,mainnet`): les
seves pàgines porten una franja que diu que la cartera no està auditada, i una cartera de mainnet només es crea o
s'importa després de marcar una casella que ho diu. Les mateixes 12 paraules donen vaults diferents a cada xarxa.

- Llegeix la cadena del servidor Esplora de Blockstream (`https://blockstream.info/api`), i del de mempool.space
  (`https://mempool.space/api`) quan aquell no respon; o del teu node, i aleshores ningú no veu res.
- Rebre diu quant costarà gastar aquell vault amb la comissió d'avui. Una despesa fa uns 1.200 vB (més que una de
  normal: la signatura PQSB és llarga), així que rep-hi força més que la comissió, o se'n quedarà la major part.
- Enviar signa i després mostra la transacció: l'envies des de la pàgina, pel servidor de la cadena, o copies l'hex al
  teu node. Un vault només es signa un cop: tria bé la comissió, perquè després no es pot apujar.
- Les despeses PQSB són transaccions estàndard normals: els nodes les retransmeten i els miners les minen tal com són,
  sense cap camí especial cap a un miner.

## D'on llegeix la cadena

Cada xarxa llegeix la cadena d'una font, que es tria a Preferències, a la pàgina (o a la configuració):

- **Un servidor Esplora**, el de per defecte a signet i mainnet. A signet, `https://mempool.space/signet/api`, i el de
  Blockstream (`https://blockstream.info/signet/api`) quan aquell no respon; a mainnet, al revés (vegeu
  [Mainnet](#mainnet)). O qualsevol altre servidor Esplora, també un de propi
  (un mempool o un esplora instal·lat per tu). No cal descarregar res, però el servidor veu les adreces dels teus
  vaults i la teva IP, i et refies del que diu que hi ha a la cadena. No et pot moure les monedes: la cartera signa a
  la teva màquina.
- **El teu node Bitcoin Core**, amb `blockfilterindex=1` (pot ser podat): ningú no veu res. Regtest només té aquesta
  opció, perquè la seva cadena només existeix a la teva màquina.

## Sense Docker

Cal Python 3.11 o posterior i una còpia de [PQSB](https://github.com/EspressoSystems/PQSB) al commit `3580b12` amb el
solver (`solver/build.sh`) i el verificador (`cargo build --release` a `verifier/`) compilats. Bitcoin Core només cal
per a regtest o per llegir del teu node. `qrcode` és opcional i dibuixa els QR.

```bash
export PQSB_APP=/camí/a/PQSB/pqai-btc-everything/implementation-app
python3 -m pqsbw --network signet serve    # llegeix de mempool.space; diu on deixa l'adreça amb el token
```

La configuració (el node, la carpeta de dades, el port, l'idioma...) va per variables d'entorn o per
`~/.config/pqsbw/config.toml`: la llista és al [README en anglès](README.md#configuration) i a
[pqsbw/config.py](pqsbw/config.py). La pàgina no té TLS: deixa-la a localhost o darrere d'un túnel.

## Els estats d'un vault

| estat | significat |
|---|---|
| Esperant | adreça donada, encara sense cap pagament |
| Entrant | un pagament al mempool |
| Protegida | un pagament confirmat: es pot gastar, un cop |
| Signada | la despesa és signada però no emesa |
| Sortint | la despesa és al mempool |
| Gastada | la despesa és confirmada |
| Repetida | més d'un pagament: aquesta versió no la gasta |
| Exposada | ha rebut diners després de signar-ne la despesa: les obertures ja són públiques |
| Gastada fora | gastat, després d'importar les paraules, per una transacció que aquesta còpia no va signar: una altra còpia de la cartera, o algú altre que té les paraules |
| ALERTA | gastat per una transacció diferent de la que va signar aquesta cartera |

## Què queda al disc

A `$PQSBW_DATA/<xarxa>/` (carpeta 700, fitxers 600): `seed.json` (les paraules, **en clar**), `state.json` (quantes
adreces s'han donat) i `vaults/N.json` (la despesa signada del vault N, desada abans de mostrar-la). A `$PQSBW_DATA/`
mateix, `web-url.txt`: l'adreça de la pàgina amb el token. Amb les paraules soles tornen els diners i l'historial; `vaults/*.json` només
importa per a una despesa signada i encara no emesa.

## Desenvolupament

[AGENTS.md](AGENTS.md) (en anglès) és la guia per a qui vulgui canviar el codi, persones o IA. Les opinions i els
issues són benvinguts.

## Crèdits i llicència

Feta sobre [PQSB](https://github.com/EspressoSystems/PQSB) d'Espresso Systems (MIT); Espresso Systems no ha revisat ni
avalat aquesta cartera. Vegeu [NOTICE](NOTICE). Aquest codi té llicència MIT ([LICENSE](LICENSE)).
