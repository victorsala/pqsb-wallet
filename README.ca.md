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
- **Cap cartera al servidor.** No es guarda res de cap cartera enlloc. Escrius les 12 paraules per obrir-la, siguin quines siguin, i tres d'elles per signar una despesa. Una sola cartera per navegador: viu a la memòria mentre el teu navegador la fa servir, i s'oblida quan la tanques (o canvies de xarxa), després de 30 minuts sense fer-la servir, i després de cinc errors seguits de les tres paraules. Ningú no et pot deixar fora: no hi ha cap lloc per ocupar.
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

Cinc passos, uns cinc minuts. Acabes amb la pàgina de la cartera al teu ordinador, a signet, on les monedes són
gratis.

### Què et cal

- Un ordinador amb **Docker** i el seu connector Compose (Linux, macOS o Windows amb Docker Desktop; x86-64 o ARM).
  `docker compose version` ha de respondre.
- **git**, i un navegador **en aquell mateix ordinador**.
- Uns 2 GB de disc per construir-la (la imatge en fa uns 260 MB), i Internet.

### 1. Baixa el codi

```bash
git clone https://github.com/victorsala/pqsb-wallet.git
cd pqsb-wallet
```

Totes les ordres de sota es fan des d'aquesta carpeta.

### 2. Construeix-la i arrenca-la

```bash
docker compose -f docker/compose.yaml up -d --build
```

El primer cop triga uns minuts: compila el PQSB d'Espresso i baixa Bitcoin Core. Acaba amb
`Container pqsb-wallet-wallet-1 Started`.

### 3. Comprova la instal·lació

```bash
docker compose -f docker/compose.yaml exec wallet pqsbw-entrypoint doctor
```

Cinc línies han de començar per `ok`: `qsb2`, `solver`, `verifier`, `job files` i `chain`. Una línia que comença per
`BAD` diu què falta (vegeu [Si alguna cosa falla](#si-alguna-cosa-falla)).

### 4. Obre la pàgina

Obre **<http://pqsbw.localhost:8771>** amb un navegador del mateix ordinador. No cal cap clau per entrar-hi: la
portada demana 12 paraules o en fa de noves.

> [!IMPORTANT]
> **Fes servir una finestra privada sense extensions.** Una extensió que pot llegir pàgines (un traductor, un gestor
> de contrasenyes, un assistent d'IA) podria llegir les 12 paraules que escrius. Una finestra privada normalment va
> sense extensions, i no deixa cap galeta ni historial quan es tanca. El millor, un navegador que no facis servir
> per a res més.

### 5. Fes una cartera i rep

1. **Crea una cartera nova.** Apunta les 12 paraules a mà, i l'empremta al costat. No es guarda res: si perds les
   paraules, perds les monedes.
2. **Rebre** ensenya una adreça. Demana monedes a una aixeta de signet i paga-les-hi.
3. Després d'una confirmació (uns deu minuts) les monedes es poden gastar amb **Enviar**.

Obrir una cartera triga uns deu segons: es llegeix de la cadena cada vegada.

### El dia a dia

| Per | Fes |
|---|---|
| aturar-la | `docker compose -f docker/compose.yaml down` |
| tornar-la a arrencar | `docker compose -f docker/compose.yaml up -d` |
| actualitzar-la | `git pull`, i després `docker compose -f docker/compose.yaml up -d --build` |
| veure'n el registre | `docker compose -f docker/compose.yaml logs wallet` |
| esborrar-ho tot | `docker compose -f docker/compose.yaml down -v --rmi local` |

Aturar-la o esborrar-la no fa perdre cap moneda: al contenidor no hi ha cap cartera, només l'obren les teves 12
paraules.

### Si alguna cosa falla

- **`port is already allocated` en arrencar.** Alguna altra cosa fa servir el port 8771. Arrenca-la en un altre, i
  obre la pàgina allà (`http://pqsbw.localhost:8781`):

  ```bash
  PQSBW_PORT=8781 docker compose -f docker/compose.yaml up -d
  ```

- **`permission denied` al sòcol de Docker (Linux).** El teu usuari no és al grup `docker`:
  `sudo usermod -aG docker $USER`, i després tanca la sessió i torna a entrar.
- **`docker: 'compose' is not a docker command`.** Falta el connector Compose: instal·la `docker-compose-plugin`
  (o Docker Desktop).
- **La construcció s'atura mentre baixa alguna cosa.** Li cal Internet (Debian, GitHub, bitcoincore.org). Torna a
  fer el pas 2: segueix des d'on s'havia aturat.
- **`doctor` diu `BAD  chain`.** El contenidor no arriba a cap servidor de la cadena. Espera uns segons després
  d'arrencar-lo i torna a fer `doctor`; si segueix igual, el contenidor no té Internet o no té DNS.
- **El navegador no troba `pqsbw.localhost`.** Firefox, Chrome i Brave coneixen el nom; Safari només des de macOS
  26. Si no, afegeix la línia `127.0.0.1 pqsbw.localhost` a `/etc/hosts`.
- **La pàgina diu `wrong host`.** Només respon amb el seu nom, `pqsbw.localhost`, perquè la seva galeta no vagi als
  altres serveis que obres com a `127.0.0.1` o `localhost`. Fes servir l'adreça del pas 4.
- **La pàgina no carrega gens.** `docker compose -f docker/compose.yaml ps` ha d'ensenyar el contenidor `running`;
  si no, el seu registre diu per què.
- **La vols des d'un altre ordinador.** La pàgina només escolta a `127.0.0.1`, a propòsit: és HTTP sense xifrar, i
  les 12 paraules que hi escrius travessarien la xarxa en clar. Des d'un altre ordinador, obre un túnel SSH i fes-hi
  servir la mateixa adreça: `ssh -L 8771:127.0.0.1:8771 tu@aquell-ordinador`.
- **Un servidor de la cadena ha caigut.** No has de fer res: n'hi ha tres, cadascun té 2 segons, i es pregunta al
  següent.
- **Vols la pàgina en català.** Tria-ho a Preferències, a dalt de la pàgina; o arrenca-la amb
  `PQSBW_LANG=ca docker compose -f docker/compose.yaml up -d`.

### Més

- **Mainnet** s'ofereix a Preferències, amb bitcoin de veritat: llegeix abans [Mainnet](#mainnet).
- **Un node signet propi**, també en un contenidor, perquè cap servidor vegi les teves adreces: afegeix
  `-f docker/compose.node.yaml` després de `-f docker/compose.yaml` a cada ordre. El node triga unes hores i ocupa
  uns 7 GB.
- **La línia d'ordres:** `docker compose -f docker/compose.yaml exec wallet pqsbw-entrypoint scan` (o `receive`,
  `show N`, `send ...`).
- **Els tests**, amb un node regtest propi: `docker compose -f docker/compose.yaml run --rm wallet test`.
- **Què porta la imatge:** el PQSB d'Espresso en un commit fix, amb el solver de CPU i el verificador, i Bitcoin
  Core 32.1 comprovat amb els hashos publicats. No porta els fitxers de PQSB que la seva llicència exclou (vegeu
  [NOTICE](NOTICE)). D'on es llegeix la cadena: [D'on llegeix la cadena](#don-llegeix-la-cadena).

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

- **Un servidor Esplora**, el de per defecte a signet i mainnet. El de Blockstream
  (`https://blockstream.info/signet/api` a signet), i després els de mempool.space i mempool.emzy.de quan aquell no respon (vegeu
  [Mainnet](#mainnet)). O qualsevol altre servidor Esplora, també un de propi
  (un mempool o un esplora instal·lat per tu). No cal descarregar res, però el servidor veu les adreces dels teus
  vaults i la teva IP, i et refies del que diu que hi ha a la cadena. No et pot moure les monedes: la cartera signa a
  la teva màquina. Tampoc no pot fer que un vault gasti la seva única signatura en una moneda que no hi és: abans de
  signar, tots els servidors que responen han de mostrar la moneda confirmada, sense gastar i com l'única que ha cobrat el
  vault (un que està caigut es deixa de banda, mentre en respongui algun). Amb
  la font per defecte són els seus tres servidors; amb un servidor triat per tu, també es pregunta pels servidors per
  defecte de la xarxa, tret que a Preferències el marquis com a teu. Una despesa antiga només s'accepta si la seva
  signatura passa l'script del vault.
- **El teu node Bitcoin Core**, amb `blockfilterindex=1` (pot ser podat): ningú no veu res. Regtest només té aquesta
  opció, perquè la seva cadena només existeix a la teva màquina.

## Sense Docker

Cal Python 3.11 o posterior i una còpia de [PQSB](https://github.com/EspressoSystems/PQSB) al commit `3580b12` amb el
solver (`solver/build.sh`) i el verificador (`cargo build --release` a `verifier/`) compilats. Bitcoin Core només cal
per a regtest o per llegir del teu node. `qrcode` és opcional i dibuixa els QR.

```bash
export PQSB_APP=/camí/a/PQSB/pqai-btc-everything/implementation-app
python3 -m pqsbw --network signet serve    # llegeix del servidor de Blockstream; després obre http://pqsbw.localhost:8771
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
| Repetida | més d'un pagament: la seva única despesa n'agafa un, el que triïs; els altres s'hi queden |
| Exposada | hi ha un pagament que la seva única despesa no agafa: aquesta cartera no el pot gastar |
| Gastada fora | gastat, després d'obrir la cartera, per una transacció que aquesta còpia no va signar: una altra còpia de la cartera, o algú altre que té les paraules |
| ALERTA | gastat per una transacció diferent de la que va signar aquesta cartera |

## Què queda al disc

Cap cartera: ni les paraules, ni una comprovació de les paraules, ni les adreces, ni les despeses. A `$PQSBW_DATA/`
(carpeta 700, fitxers 600), res.
A `$PQSBW_DATA/<xarxa>/`, `config.json` si s'ha triat un servidor de la cadena per a aquella xarxa a Preferències. Mentre
un vault signa, els fitxers del cercador, que en tenen els secrets, són en una carpeta en memòria (`PQSBW_JOBS` si hi és; si no, `pqsbw-jobs-<uid>` a `$XDG_RUNTIME_DIR` o a `/dev/shm`),
i després s'esborren. Només si la màquina no en té cap van a `jobs/sign-*/` d'aquesta carpeta, al disc, i la cartera
ho avisa en arrencar.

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
