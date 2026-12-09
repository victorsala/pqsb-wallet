# pqsb-wallet

**Una cartera de Bitcoin senzilla i protegida contra els ordinadors quàntics, que es pot fer servir avui.** 

[![mempool.space mostrant una despesa SegWit PQSB a mainnet amb l'etiqueta Post-Quantum](docs/img/mempool-post-quantum.png)](https://mempool.space/tx/0dd1440905edbc2ad4feadb31aba6fef6d4d218124bcbded6f284192efff8c25)

*Una despesa SegWit PQSB amb dues sortides a mainnet, que mempool.space marca com a Post-Quantum.*

Cada sat entra en un vault SegWit de [PQSB](https://github.com/EspressoSystems/PQSB) (Practical Quantum Safe Bitcoin) d'Espresso Systems, s'hi queda i en surt, i el canvi va a un vault nou. Ni una sola adreça normal.

Com que fa servir SegWit PQSB (`p2wsh-tags`, nivell 80), les seves despeses caben dins els límits estàndard de retransmissió de P2WSH: no cal cap soft fork, i els nodes de Bitcoin les retransmeten i les validen avui mateix, a regtest, signet i mainnet.

[English](README.md)

> **Experimental i sense auditar. Posa-hi només el que et puguis permetre perdre.** Ningú no ha revisat aquest codi, ni el disseny i el codi de PQSB en què es basa. El servidor no guarda cap cartera: escrius les 12 paraules per obrir-la, i la pàgina la té a la memòria mentre és oberta, així que la màquina on corre i el navegador on les escrius han de ser de confiança. Mainnet hi és perquè puguis provar-la amb bitcoin de veritat (només quantitats petites). Prova-la abans a signet, on les monedes són gratis.

## Captures

Una cartera a signet.

![La pàgina d'inici, Rebre i Enviar d'una cartera a signet](docs/img/screens-1-ca.png)

*La pàgina d'inici amb el saldo, Rebre amb l'adreça d'un vault buit, i Enviar, que comença triant el vault que es gasta.*

![Els vaults, l'historial i un vault amb la despesa al mempool](docs/img/screens-2-ca.png)

*Els vaults i el seu estat, l'historial amb el canvi de cada despesa, i un vault amb la despesa al mempool.*

## Què fa

- **La còpia de sempre: 12 paraules.** Una frase BIP39 estàndard genera, de manera determinista, milers de vaults postquàntics amb una derivació congelada i amb vectors de prova (`pqsb-wallet/v1`, vegeu
  [docs/DERIVATION.md](docs/DERIVATION.md)). La derivació és pròpia d'aquest projecte: altres carteres no trobaran aquests vaults.
- **Cap cartera al servidor.** No es guarda res de cap cartera enlloc. Escrius les 12 paraules per obrir-la, siguin quines siguin, i tres d'elles per signar una despesa. Una sola cartera alhora: viu a la memòria mentre el teu navegador la fa servir, i s'oblida quan la tanques (o canvies de xarxa), després de 30 minuts sense fer-la servir o de 8 hores en total, i després de cinc errors seguits de les tres paraules. Ningú no et pot deixar fora: no hi ha cap lloc per ocupar.
- **Es reconstrueix amb les paraules, sense descarregar res.** Els saldos, l'historial i les despeses es llegeixen de la cadena cada cop que s'obre, a través d'un servidor Esplora (per defecte, mempool.space a signet i Blockstream a mainnet) o del teu node Bitcoin Core. Amb les 12 paraules n'hi ha prou.
- **Una despesa per vault, sense excepcions.** Un vault PQSB només es pot signar un cop: una segona signatura en revelaria més secrets. Una despesa paga els destinataris i envia el canvi a un vault nou. Mentre la cartera és oberta, guarda cada despesa abans de mostrar-la i no signa mai un vault dos cops; un vault gastat a la cadena no es torna a signar mai. Una despesa signada i mai enviada s'oblida amb la cartera: si no arriba mai a la cadena, el vault es torna a signar.
- **Comprovada abans d'emetre-la.** Cada transacció passa pel model de l'script de PQSB, per la biblioteca de consens de Bitcoin Core i per les regles de retransmissió de P2WSH abans que la cartera se la guardi. Abans de signar, tots els servidors de la cadena que fa servir han d'estar d'acord que la moneda hi és, confirmada i sense gastar.
- **Web sense JavaScript i línia d'ordres.** Saldos, rebre amb codi QR, enviar, cada vault en detall i un historial per dies amb filtres i el saldo després de cada moviment. Es pot canviar la xarxa (`regtest`, `signet`, `mainnet`), l'idioma (català, anglès), la unitat (`sats`, `BTC`) i el servidor de la cadena, o fer-ho tot des de la línia d'ordres.
- **Sense dependre'n.** Exporta qualsevol vault amb `lock-json` i gestiona'l amb les eines de PQSB.

## Com funciona avui

La majoria de propostes postquàntiques per a Bitcoin necessiten canvis al protocol que encara són lluny.
`pqsb-wallet` fa servir **SegWit PQSB**, que construeix cada vault com un script P2WSH estàndard de 2.686 bytes que cap dins els límits de retransmissió d'avui: no cal cap canvi de consens. El paper i el codi de PQSB expliquen la construcció i per què és segura davant dels ordinadors quàntics.

Al nivell 80, l'anàlisi de PQSB situa la falsificació d'una despesa en uns 2^80 de feina clàssica, mentre que signar en demana uns 2^27,5 intents de mitjana (uns 185 milions): uns quants segons en un portàtil recent o en quatre nuclis x86 amb les extensions SHA, segons les xifres d'Espresso. Ja s'han minat a mainnet despeses de cadenats SegWit PQSB anteriors; les del cadenat d'aquesta cartera, el de les etiquetes, s'han minat a signet, que té les mateixes regles de retransmissió.

## Provar-la amb Docker

```bash
git clone https://github.com/victorsala/pqsb-wallet.git && cd pqsb-wallet
docker compose -f docker/compose.yaml up -d --build
docker compose -f docker/compose.yaml exec wallet pqsbw-entrypoint url
```

L'última ordre escriu l'adreça de la pàgina, `http://pqsbw.localhost:8771/?t=…`: obre-la amb un navegador del mateix
ordinador. El seu token serveix un sol cop: obre una sessió en aquell navegador i ho oblida tot (qualsevol altre navegador que
hi fos en queda fora, amb la cartera que tingués oberta: només n'hi ha un dins alhora), i després el fitxer té una
adreça nova, així que torna a fer l'ordre per tornar a entrar. Una sessió s'acaba després de 12 hores sense fer-la servir
o quan la pàgina es reinicia; tancar la cartera no la tanca, i tornar-hi només demana les 12 paraules. La pàgina només escolta a
`127.0.0.1:8771`, amb un nom propi perquè la seva galeta no vagi als altres serveis que obres com a 127.0.0.1 o
localhost. Firefox i Chrome
coneixen `pqsbw.localhost`; Safari només des de macOS 26 (en un macOS més antic, afegeix la línia
`127.0.0.1 pqsbw.localhost` a `/etc/hosts`). Per veure-la en català,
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
s'obre després de marcar una casella que ho diu. Les mateixes 12 paraules donen vaults diferents a cada xarxa.

- Llegeix la cadena del servidor Esplora de Blockstream (`https://blockstream.info/api`), i del de mempool.space
  (`https://mempool.space/api`) quan aquell no respon; o del teu node, i aleshores ningú no veu res.
- Rebre diu quant costarà gastar aquell vault amb la comissió d'avui. Una despesa fa uns 1.220 vB (més que una de
  normal: la signatura PQSB és llarga), així que rep-hi força més que la comissió, o se'n quedarà la major part.
- «Signa i envia» signa el resum que has comprovat i l'envia tot seguit, pel servidor de la cadena. «Només signa» el
  guarda mentre la cartera és oberta, per enviar-lo més tard des de la pàgina o copiant-ne l'hex al teu node. Un vault només es signa un cop: tria bé la comissió, perquè després no es pot apujar. Una comissió de més
  d'una quarta part del que surt de la cartera, de més de 10 vegades l'estimació del servidor o de més de 100 sat/vB
  demana marcar una casella abans. El canvi només va a la comissió quan mai no podria pagar la seva pròpia despesa, ni
  a 1 sat/vB (uns 1.200 sats); si és més, va a un vault nou, que pot esperar que baixin les comissions.
- Rebre dona el primer vault que no ha rebut mai res. Si en demanes més amb la cartera oberta, dona els següents; si
  la tanques i hi tornes, torna a donar els que encara no han cobrat. No en dona cap de nou mentre les 19 últimes
  adreces donades no s'hagin cobrat: una cartera oberta mira 20 vaults més enllà de l'últim usat (100 quan s'obre, i a
  Vaults amb «Mira 100 vaults més enllà»).
- Les despeses PQSB són transaccions estàndard normals: els nodes les retransmeten i els miners les minen tal com són,
  sense cap camí especial cap a un miner.

## D'on llegeix la cadena

Cada xarxa llegeix la cadena d'una font, que es tria a Preferències, a la pàgina (o a la configuració):

- **Un servidor Esplora**, el de per defecte a signet i mainnet. A signet, `https://mempool.space/signet/api`, i el de
  Blockstream (`https://blockstream.info/signet/api`) quan aquell no respon; a mainnet, al revés (vegeu
  [Mainnet](#mainnet)). O qualsevol altre servidor Esplora, també un de propi
  (un mempool o un esplora instal·lat per tu). No cal descarregar res, però el servidor veu les adreces dels teus
  vaults i la teva IP, i et refies del que diu que hi ha a la cadena. No et pot moure les monedes: la cartera signa a
  la teva màquina. Tampoc no pot fer que un vault gasti la seva única signatura en una moneda que no hi és: abans de
  signar, més d'un servidor ha de mostrar la moneda confirmada, sense gastar i com l'única que ha cobrat el vault. Amb
  la font per defecte són els seus dos servidors; amb un servidor triat per tu, també es pregunta pels servidors per
  defecte de la xarxa, tret que a Preferències el marquis com a teu. Una despesa antiga només s'accepta si la seva
  signatura passa l'script del vault. Si un dels servidors no respon, no es pot signar fins que torni, o fins que
  llegeixis la cadena del teu node.
- **El teu node Bitcoin Core**, amb `blockfilterindex=1` (pot ser podat): ningú no veu res. Regtest només té aquesta
  opció, perquè la seva cadena només existeix a la teva màquina.

## Sense Docker

Cal Python 3.11 o posterior i una còpia de [PQSB](https://github.com/EspressoSystems/PQSB) al commit `3580b12` amb el
solver (`solver/build.sh`) i el verificador (`cargo build --release` a `verifier/`) compilats. Bitcoin Core només cal
per a regtest o per llegir del teu node. `qrcode` és opcional i dibuixa els QR.

```bash
export PQSB_APP=/camí/a/PQSB/pqai-btc-everything/implementation-app
python3 -m pqsbw --network signet serve    # llegeix de mempool.space; diu on deixa l'adreça amb el token
python3 -m pqsbw url                       # una adreça nova (cadascuna serveix un cop; l'anterior deixa de servir)
```

La configuració (el node, la carpeta de dades, el port, l'idioma...) va per variables d'entorn o per
`~/.config/pqsbw/config.toml`: la llista és al [README en anglès](README.md#configuration) i a
[pqsbw/config.py](pqsbw/config.py). La pàgina no té TLS: deixa-la a localhost o darrere d'un túnel.

## Els estats d'un vault

| estat | significat |
|---|---|
| A punt per rebre | adreça donada, encara sense cap pagament: l'únic tipus de vault que s'ha de donar |
| Entrant | un pagament al mempool |
| Protegida | un pagament confirmat: es pot gastar, un cop |
| Signada | la despesa és signada però no emesa |
| Sortint | la despesa és al mempool |
| Gastada | la despesa és confirmada |
| Repetida | més d'un pagament: aquesta versió no la gasta |
| Exposada | ha rebut diners després de signar-ne la despesa: les obertures ja són públiques |
| Gastada fora | gastat, després d'obrir la cartera, per una transacció que aquesta còpia no va signar: una altra còpia de la cartera, o algú altre que té les paraules |
| ALERTA | gastat per una transacció diferent de la que va signar aquesta cartera |

## Què queda al disc

Cap cartera: ni les paraules, ni una comprovació de les paraules, ni les adreces, ni les despeses. A `$PQSBW_DATA/`
(carpeta 700, fitxers 600), `web-url.txt`: la propera adreça de la pàgina amb el token (cadascuna serveix un sol cop).
A `$PQSBW_DATA/<xarxa>/`, `config.json` si s'ha triat un servidor de la cadena per a aquella xarxa a Preferències. Mentre
un vault signa, els fitxers del cercador, que en tenen els secrets, són a `jobs/sign-*/` d'aquesta carpeta, o a
`PQSBW_JOBS` si hi és (una carpeta en memòria, com una de `/run`), i després s'esborren.

Fins a la 0.9.2, la carpeta de cada xarxa guardava la seva cartera: `wallet.json`, `state.json`, `vaults/` i, fins a
la 0.8.9, `seed.json` amb les paraules en clar. Aquesta versió no en llegeix cap, i la pàgina ho diu quan arrenca. Un cop
confirmades totes les despeses d'aquella cartera, es poden esborrar; `seed.json` esborra'l igualment (una còpia de
seguretat o una instantània de la carpeta encara el té).

Les paraules es queden a la memòria del procés de la pàgina fins que es reinicia, també després de tancar la cartera: Python
no pot sobreescriure el que allibera. Qui sigui root al servidor, o pugui llegir aquest procés, les pot trobar.
Reinicia la pàgina després de fer servir la cartera si això t'importa. Des d'un script, llegeix-les un cop sense eco i
passa-les per una canonada, perquè no quedin a l'historial de la shell:
`read -rs W; printf '%s\n' "$W" | python3 -m pqsbw receive; unset W`.

## Desenvolupament

[AGENTS.md](AGENTS.md) (en anglès) és la guia per a qui vulgui canviar el codi, persones o IA. Les opinions i els
issues són benvinguts.

## Crèdits i llicència

Feta sobre [PQSB](https://github.com/EspressoSystems/PQSB) d'Espresso Systems (MIT); Espresso Systems no ha revisat ni
avalat aquesta cartera. Vegeu [NOTICE](NOTICE). Aquest codi té llicència MIT ([LICENSE](LICENSE)).
