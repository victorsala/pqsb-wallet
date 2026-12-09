"""The page's languages, English (the language of the code) and Catalan, and its units, sats and BTC.

t(text, **fields) gives the text in the language of the request being answered (set_lang), with its str.format fields
filled after the translation. CA maps each English text to its Catalan; one missing from it shows in English. A text
can hold markup: the catalogue is ours, and the fields that come from outside are escaped before they are filled in.

amount(v) writes v sats in the unit of the request (set_unit), with its name; amount_n(v) without it. The wallet
itself counts in sats only: parse_amount turns what was typed in a unit back into sats.
"""
import re
import threading
import time

LANGS = {'en': 'English', 'ca': 'Català'}
UNITS = {'sats': 'sats', 'btc': 'BTC'}
COIN = 100_000_000
_now = threading.local()                    # one request a thread (ThreadingHTTPServer)


def set_lang(code):
    _now.lang = code if code in LANGS else 'en'


def lang():
    return getattr(_now, 'lang', 'en')


def set_unit(code):
    _now.unit = code if code in UNITS else 'sats'


def unit_code():
    return getattr(_now, 'unit', 'sats')


def unit():
    """The unit's name, as the page writes it: sats or BTC."""
    return UNITS[unit_code()]


def t(text, **fields):
    if lang() == 'ca':
        text = CA.get(text, text)
    return text.format(**fields) if fields else text


def plural(n, one, many):
    """one and many hold {n}: plural(3, '{n} vault', '{n} vaults')."""
    return t(one if n == 1 else many, n=count(n))


def count(v):
    """A whole number with its thousands marked: 1.234.567 in Catalan, 1,234,567 in English."""
    return f'{v:,}'.replace(',', '.') if lang() == 'ca' else f'{v:,}'


def amount_n(v):
    """v sats in the request's unit, without its name: 134,190 or 0.00134190 (0,00134190 in Catalan)."""
    if unit_code() == 'sats':
        return count(v)
    whole, frac = divmod(abs(v), COIN)
    return ('-' if v < 0 else '') + count(whole) + (',' if lang() == 'ca' else '.') + f'{frac:08d}'


def amount(v):
    """v sats in the request's unit, with its name: 134,190 sats or 0.00134190 BTC."""
    return f'{amount_n(v)} {unit()}'


def amount_input(v):
    """v sats as an amount field of a form holds it in the request's unit: 134190, or 0.0013419."""
    if unit_code() == 'sats':
        return str(v)
    whole, frac = divmod(v, COIN)
    return f'{whole}.{frac:08d}'.rstrip('0').rstrip('.')


def parse_amount(text, code):
    """The sats of an amount typed in unit `code` (sats: a whole number; btc: up to 8 decimals, with a point or a
    comma); None if it is not one."""
    text = text.strip()
    if code == 'sats':
        return int(text) if text.isdigit() else None
    m = re.fullmatch(r'(\d*)[.,]?(\d{0,8})', text)
    if not m or not (m.group(1) or m.group(2)):
        return None
    return int(m.group(1) or 0) * COIN + int((m.group(2) or '0').ljust(8, '0'))


def num(x, digits=None):
    """A number with a decimal comma in Catalan: 2,5 sat/vB."""
    s = f'{x:g}' if digits is None else f'{x:.{digits}f}'
    return s.replace('.', ',') if lang() == 'ca' else s


MONTHS = {'en': 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(),
          'ca': 'gen. febr. març abr. maig juny jul. ag. set. oct. nov. des.'.split()}
MONTHS_FULL = {'en': 'January February March April May June July August September October November December'.split(),
               'ca': 'gener febrer març abril maig juny juliol agost setembre octubre novembre desembre'.split()}


def day_label(when):
    """Today, Yesterday, or the date: '6 December' / '6 de desembre', '3 d'abril'; the year when it is not this one."""
    if not when:
        return t('No date')
    lt, now = time.localtime(when), time.time()
    if lt[:3] == time.localtime(now)[:3]:
        return t('Today')
    if lt[:3] == time.localtime(now - 86400)[:3]:
        return t('Yesterday')
    other_year = lt.tm_year != time.localtime(now).tm_year
    m = MONTHS_FULL[lang()][lt.tm_mon - 1]
    if lang() == 'ca':
        d = f"{lt.tm_mday} d'{m}" if m[0] in 'aeiou' else f'{lt.tm_mday} de {m}'
        return d + (f' de {lt.tm_year}' if other_year else '')
    return f'{lt.tm_mday} {m}' + (f' {lt.tm_year}' if other_year else '')


def short_when(when, day=False):
    """The time today; the day and the time on another day, or always with day=True: '8 Dec 16:39', '8 des. 16:39',
    with the year when it is not this one."""
    if not when:
        return ''
    lt, today = time.localtime(when), time.localtime()
    on = ''
    if day or lt[:3] != today[:3]:
        on = f'{lt.tm_mday} {MONTHS[lang()][lt.tm_mon - 1]} ' + (f'{lt.tm_year} ' if lt.tm_year != today.tm_year else '')
    return f'{on}{lt.tm_hour:02d}:{lt.tm_min:02d}'


CA = {
    # the statuses of a vault: name, then what it means
    'Ready to receive': 'A punt per rebre',
    'address given, no payment yet': 'adreça donada, encara sense cap pagament',
    'Incoming': 'Entrant',
    'a payment in the mempool, not confirmed': 'un pagament al mempool, sense confirmar',
    'Protected': 'Protegida',
    'a confirmed payment: it can be spent once': 'un pagament confirmat: es pot gastar un cop',
    'Signed': 'Signada',
    'the spend is signed but not sent': 'la despesa és signada però no emesa',
    'Outgoing': 'Sortint',
    'the spend is in the mempool': 'la despesa és al mempool',
    'Spent': 'Gastada',
    'the spend is confirmed: this vault is no longer used': 'la despesa és confirmada: aquest vault ja no es fa servir',
    'Paid twice': 'Repetida',
    'it got more than one payment: this version only spends vaults with one':
        "ha rebut més d'un pagament: aquesta versió només gasta vaults amb un",
    'Exposed': 'Exposada',
    'it got money after its spend was signed: its openings are already public':
        'ha rebut diners després de signar-ne la despesa: les obertures ja són públiques',
    'ALERT': 'ALERTA',
    'spent by a transaction other than the one this wallet signed':
        'gastat per una transacció diferent de la que aquesta cartera va signar',
    'Spent elsewhere': 'Gastada fora',
    'spent, after the words were imported, by a transaction this copy did not sign. If you did not make it from another '
    'copy of the wallet, someone else has your words':
        "gastat després d'importar les paraules per una transacció que aquesta còpia no va signar. Si no la vas fer tu "
        "des d'una altra còpia de la cartera, algú més té les teves paraules",
    'Unused': 'Lliure',
    'never given': 'mai donada',
    # where a spend this copy did not sign comes from
    'rebuilt from the chain when the words were imported: it was already there, and only the one with the words can '
    'spend a vault':
        'reconstruïda de la cadena en importar les paraules: ja hi era, i només qui té les paraules pot gastar un vault',
    'rebuilt from the chain: this copy did not sign it, but its change goes to a new vault only the one with the words '
    'knows':
        'reconstruïda de la cadena: no la va signar aquesta còpia, però el canvi va a un vault nou que només coneix qui '
        'té les paraules',
    # the 12 words
    'write the 12 words': 'cal escriure 12 paraules',
    'the checksum does not match: a word is wrong or out of place':
        'la suma de control no quadra: hi ha una paraula errònia o fora de lloc',
    'Word {n} is not in the BIP39 word list': 'La paraula {n} no és a la llista de paraules BIP39',
    # dates
    'No date': 'Sense data',
    'Today': 'Avui',
    'Yesterday': 'Ahir',
    # every page
    'PQSB wallet': 'Cartera PQSB',
    'Preferences': 'Preferències',
    'Network': 'Xarxa',
    'You logged out of this browser.': "Has tancat la sessió en aquest navegador.",
    'This page needs its address with the token.': "Aquesta pàgina necessita la seva adreça amb el token.",
    'To open the wallet, open the address in web-url.txt, in the data folder of the server. Each one works once, and the file then holds a new one. A session ends after 12 hours unused, on logging out or when the server restarts.':
        "Per obrir la cartera, obre l'adreça de web-url.txt, a la carpeta de dades del servidor. Cada adreça serveix un sol cop, i després el fitxer en té una de nova. Una sessió s'acaba després de 12 hores sense fer-la servir, en tancar-la o quan el servidor es reinicia.",
    'That address was used already: each one opens the page once.':
        'Aquesta adreça ja es va fer servir: cadascuna obre la pàgina un sol cop.',
    'a private test chain of this machine, with coins made on demand':
        "una cadena de proves privada d'aquesta màquina, amb monedes fetes quan cal",
    'the public test network: its coins have no value': 'la xarxa de proves pública: les seves monedes no tenen valor',
    'a wallet': 'amb cartera',
    'no wallet yet': 'encara sense cartera',
    'This server offers only {net}: PQSBW_NETWORKS says which networks it offers.':
        'Aquest servidor només ofereix {net}: PQSBW_NETWORKS diu quines xarxes ofereix.',
    'whole numbers: 100,000,000 make a bitcoin': 'nombres enters: 100.000.000 fan un bitcoin',
    'bitcoins, with 8 decimals': 'bitcoins, amb 8 decimals',
    'Preferences saved.': 'Preferències desades.',
    'Wallet': 'Cartera',
    'Close the wallet: it erases it from this server (the records of its spends), once you show you have the words. '
    'The money stays on the chain.':
        "Tancar la cartera l'esborra d'aquest servidor (els registres de les seves despeses), un cop demostres que "
        "tens les paraules. Els diners es queden a la cadena.",
    'Lock it: this browser stops using the 12 words, and asks for them again. It also happens after 30 minutes unused, '
    'and 8 hours after you typed them.':
        "Bloqueja-la: aquest navegador deixa de fer servir les 12 paraules, i te les torna a demanar. També passa sol "
        "després de 30 minuts sense fer-la servir, i 8 hores després d'haver-les escrit.",
    'Lock the wallet': 'Bloqueja la cartera',
    'Each network has its own wallet and its own words.': 'Cada xarxa té la seva cartera i les seves paraules.',
    'Language': 'Idioma',
    'Unit': 'Unitat',
    'Fees are always in sat/vB.': 'Les comissions sempre van en sat/vB.',
    'Save': 'Desa',
    'Session': 'Sessió',
    'Log out of this browser: the session ends on the server too. To come back, open the address in web-url.txt again.':
        "Tanca la sessió en aquest navegador: també s'acaba al servidor. Per tornar-hi, obre un altre cop l'adreça de web-url.txt.",
    'Log out': 'Tanca la sessió',
    'Connected: it reads the chain from {where}.': 'Connectada: ara llegeix la cadena des de: {where}.',
    'Chain server': 'Servidor de la cadena',
    'It reads the {net} chain from {where}.': 'Llegeix la cadena de {net} des de: {where}.',
    'That server is on {on}, not on {net}, so nothing changed.': "Aquest servidor és de {on}, no de {net}, i no s'ha canviat res.",
    'another chain': 'una altra cadena',
    'Where it reads the chain is changed in Preferences.': "D'on llegeix la cadena es canvia a Preferències.",
    'The default': 'El de per defecte',
    'An Esplora server': 'Un servidor Esplora',
    'mempool.space, Blockstream or one of your own; nothing to download':
        "mempool.space, Blockstream o un de propi; no cal descarregar res",
    'Your own Bitcoin Core node': 'El teu node Bitcoin Core',
    'with -blockfilterindex=1, and a user and password (rpcauth)': 'amb -blockfilterindex=1, i un usuari i contrasenya (rpcauth)',
    'Esplora server': 'Servidor Esplora',
    'Bitcoin Core: address': 'Bitcoin Core: adreça',
    'Bitcoin Core: user': 'Bitcoin Core: usuari',
    'Bitcoin Core: password': 'Bitcoin Core: contrasenya',
    'A public server sees the addresses of your vaults and your IP address, and you trust it for what it says is on the '
    'chain. Your own node shows nothing to anyone.':
        "Un servidor públic veu les adreces dels teus vaults i la teva IP, i et refies del que diu que hi ha a la cadena. "
        "El teu node no ensenya res a ningú.",
    'Connect': 'Connecta',
    'The Esplora server is an address that starts with https:// (or http://).':
        "El servidor Esplora és una adreça que comença per https:// (o http://).",
    'Your node needs its address (http://...), a user and a password.':
        'El teu node necessita la seva adreça (http://...), un usuari i una contrasenya.',
    'Could not connect, so nothing changed: {why}': "No s'ha pogut connectar, i no s'ha canviat res: {why}",
    '← Home': '← Inici',
    'Error': 'Error',
    'Could not do it': "No s'ha pogut fer",
    'internal error: see the service log': 'error intern: mira el registre del servei',
    'That page was of {was}, and the wallet is now on {now}: nothing was done. Open the page again.':
        "Aquella pàgina era de {was}, i ara la cartera és a {now}: no s'ha fet res. Torna a obrir la pàgina.",
    'another network': 'una altra xarxa',
    'There is no new address yet: the last {n} given have not been paid. A wallet restored from its words looks only '
    '{gap} vaults past the last one used, and it would not find a payment further on. Give this one, or wait until one '
    'of them is paid.':
        "Encara no hi ha cap adreça nova: les {n} últimes que s'han donat no s'han cobrat. Una cartera restaurada des de "
        "les paraules només mira {gap} vaults més enllà de l'últim usat, i no trobaria un pagament més lluny. Dona "
        "aquesta, o espera que se'n cobri alguna.",
    'Missing coins?': 'Hi falten monedes?',
    'The wallet looks {gap} vaults past the last one used ({deep} after an import). A payment to an address given '
    'further on, by an older version that gave more in a row, shows up if it looks further.':
        "La cartera mira {gap} vaults més enllà de l'últim usat ({deep} després d'importar). Un pagament a una adreça "
        "donada més lluny, per una versió antiga que en donava més seguides, apareix si mira més enllà.",
    'Look {n} vaults further': 'Mira {n} vaults més enllà',
    'Read {n} vaults from the chain.': "S'han llegit {n} vaults de la cadena.",
    'the fee rate «{r}» is not a number of sat/vB': 'la comissió «{r}» no és un nombre de sat/vB',
    'it is {pct} % of what leaves the wallet': 'és el {pct} % del que surt de la cartera',
    'it is more than {r} sat/vB': 'passa de {r} sat/vB',
    'it is more than {k} times the estimate of the chain source ({r} sat/vB)':
        "és més de {k} vegades l'estimació de la font de la cadena ({r} sat/vB)",
    'This fee is high: {why}. A vault cannot be signed again with another fee.':
        'Aquesta comissió és alta: {why}. Un vault no es pot tornar a signar amb una altra comissió.',
    'Yes, I want to pay this fee: {fee}.': 'Sí, vull pagar aquesta comissió: {fee}.',
    'The change, {x}, could not pay for its own spend even at 1 sat/vB: it goes to the fee.':
        'El canvi, {x}, no podria pagar la seva pròpia despesa ni a 1 sat/vB: va a la comissió.',
    '{r} sat/vB with the change, {n} vB': '{r} sat/vB amb el canvi, {n} vB',
    'A server alone could make up a coin: before signing, the wallet also asks {who} about it.':
        "Un servidor sol podria inventar-se una moneda: abans de signar, la cartera també en pregunta a {who}.",
    ' and ': ' i ',
    'Sign and send ({net})': 'Signa i envia ({net})',
    'Only sign: I will send it later, or from my own node': "Només signa: l'enviaré més tard, o des del meu node",
    'Spend signed and saved, but it could not be sent: {why}. Send it again below, or from your own node.':
        "Despesa signada i desada, però no s'ha pogut enviar: {why}. Torna-la a enviar aquí sota, o des del teu node.",
    'Every address given so far has been paid or used. Ask for a new one.':
        "Totes les adreces donades fins ara ja han cobrat o s'han fet servir. Demana'n una de nova.",
    'No address given yet. Ask for one.': "Encara no s'ha donat cap adreça. Demana'n una.",
    'There is no new address yet: the last {n} given have not been paid, and the empty ones are kept for spends signed '
    'and not sent (their change, or a payment to them). Send those spends, or wait until one of the addresses is paid.':
        "Encara no hi ha cap adreça nova: les {n} últimes que s'han donat no s'han cobrat, i les buides estan reservades "
        "per a despeses signades i no enviades (el seu canvi, o un pagament que hi fan). Envia aquestes despeses, o "
        "espera que es cobri alguna de les adreces.",
    'The chain could not be read now, so the movements are not shown.':
        "Ara no s'ha pogut llegir la cadena, i no es mostren els moviments.",
    'Sessions open now, in any browser, this one included: {n}. Logging them all out ends this one too.':
        "Sessions obertes ara, en qualsevol navegador, aquesta inclosa: {n}. Si les tanques totes, també es tanca aquesta.",
    'Log out every session': 'Tanca totes les sessions',
    'This wallet reads the chain from a source of your own, which sees nothing; a link to mempool.space tells mempool.space which transaction you look at.':
        "Aquesta cartera llegeix la cadena d'una font teva, que no veu res; un enllaç a mempool.space li diu quina transacció mires.",
    'The chain server chosen in Preferences stays, for the next wallet of this network.':
        'El servidor de la cadena triat a Preferències es queda, per a la pròxima cartera d\'aquesta xarxa.',
    'This network has no default server to ask too: the wallet believes this one alone.':
        "Aquesta xarxa no té cap servidor per defecte a qui preguntar també: la cartera es creu aquest sol.",
    'Marked as your own server: the wallet believes it alone.':
        'Marcat com a servidor teu: la cartera se\'l creu sense preguntar a ningú més.',
    'This Esplora server is my own: believe it alone. Otherwise, before signing, the wallet also asks the default servers about the coin.':
        "Aquest servidor Esplora és meu: creu-te'l sense preguntar a ningú més. Si no, abans de signar, la cartera també pregunta per la moneda als servidors per defecte.",
    'the wallet is busy (signing?): try again in a while':
        "la cartera està ocupada (signant?): torna-ho a provar d'aquí a una estona",
    'QR code of the address': "codi QR de l'adreça",
    # no wallet
    'Wallet closed: it was erased from this server. The money stays on the chain and comes back if you import the '
    'words.':
        "Cartera tancada: s'ha esborrat d'aquest servidor. Els diners continuen a la cadena i tornen si n'importes les "
        "paraules.",
    'No wallet': 'Cap cartera',
    'The node is still syncing: block {h} of {all}. Wait for it before you make or import a wallet.':
        "El node encara s'està sincronitzant: bloc {h} de {all}. Espera't abans de crear o importar una cartera.",
    'The node is still syncing (block {h} of {all}): the balances may be behind.':
        "El node encara s'està sincronitzant (bloc {h} de {all}): els saldos poden anar endarrerits.",
    'Every address of this wallet is a PQSB vault, and all of them come from 12 words. Make a new one or import the '
    'words of one you have.':
        "Cada adreça d'aquesta cartera és un vault PQSB, i tots surten de 12 paraules. Fes-ne una de nova o importa les "
        "paraules d'una que ja tens.",
    'New wallet': 'Cartera nova',
    '12 new words to write down': '12 paraules noves per apuntar',
    'Import words': 'Importa paraules',
    'restore a wallet: its vaults and balances come from the chain':
        'restaura una cartera: els vaults i els saldos surten de la cadena',
    'Word {n}': 'Paraula {n}',
    '<b>2. Check that you have them.</b> Type these three of the words you wrote down.':
        '<b>2. Comprova que les tens.</b> Escriu aquestes tres paraules de les que has apuntat.',
    'Create the wallet': 'Crea la cartera',
    'See the words again': 'Torna a veure les paraules',
    'It is a test network, but practise as if it were real.': 'És una xarxa de proves, però practica-ho com si fos de debò.',
    'This is real bitcoin: whoever has these words has the money.': 'Això és bitcoin de veritat: qui tingui aquestes paraules té els diners.',
    'real bitcoin, with a wallet nobody has audited: only what you can afford to lose':
        'bitcoin de veritat, amb una cartera que ningú no ha auditat: només el que et puguis permetre perdre',
    'Real bitcoin. This wallet has not been audited: put in it only what you can afford to lose.':
        'Bitcoin de veritat. Aquesta cartera no està auditada: posa-hi només el que et puguis permetre perdre.',
    'I understand: this wallet has not been audited, and I can lose what I put in it.':
        'Ho entenc: aquesta cartera no està auditada, i puc perdre el que hi posi.',
    'Tick the box first: this wallet has not been audited.': 'Primer marca la casella: aquesta cartera no està auditada.',
    'Spending this vault will cost about {fee} at today’s {rate} sat/vB ({vb} vB): receive well above that, or the fee takes most of it.':
        "Gastar aquest vault costarà uns {fee} a {rate} sat/vB, el preu d'avui ({vb} vB): rep-hi força més, o la comissió se'n quedarà la major part.",
    'The server gives no estimate: write a fee rate (mempool.space shows today’s).':
        "El servidor no dona cap estimació: escriu una comissió (mempool.space mostra la d'avui).",
    '<b>1. Write down the 12 words</b> by hand, in order, and keep them away from the computer. Whoever has them has '
    'the money, and without them it cannot be recovered.':
        "<b>1. Apunta les 12 paraules</b> a mà, en ordre, i guarda-les fora de l'ordinador. Qui les tingui té els "
        "diners, i sense elles no es poden recuperar.",
    'This server does not keep them: you will type them to open the wallet.':
        'Aquest servidor no les guarda: les escriuràs per obrir la cartera.',
    'I have written them down': 'Ja les he apuntades',
    'Other words': 'Unes altres paraules',
    'A word is not the right one. Look at them again.': 'Alguna paraula no és la que toca. Mira-les un altre cop.',
    'This node is pruned: it only keeps the blocks from {first} on. A wallet with money received earlier would need an '
    'unpruned node.':
        'Aquest node és podat: només guarda els blocs des del {first}. Una cartera amb diners rebuts abans necessitaria '
        'un node sense podar.',
    'From block 0 it reads everything.': 'Des del bloc 0 ho llegeix tot.',
    'Type the 12 words of the wallet, in order. The vaults, the balances and the spends are read again from the chain.':
        'Escriu les 12 paraules de la cartera, en ordre. Els vaults, els saldos i les despeses es tornen a llegir de la '
        'cadena.',
    'The 12 words': 'Les 12 paraules',
    'First block to read': 'Primer bloc que cal llegir',
    'If you know the block of when you made it, put it in: reading will be faster.':
        "Si saps el bloc de quan la vas crear, posa'l: la lectura anirà més de pressa.",
    'Restore the wallet': 'Restaura la cartera',
    'the first block must be a number between {a} and {b}': 'el primer bloc ha de ser un nombre entre {a} i {b}',
    # closing
    'Close the wallet': 'Tanca la cartera',
    'It cannot be closed now: vault {links} has a spend signed but not sent. Only this copy knows it. If you close and '
    'then restore, the vault could be signed again, and each signature shows more of its secrets. Send it first.':
        'Ara no es pot tancar: el vault {links} té una despesa signada però no emesa. Només aquesta còpia la coneix. Si '
        'tanques i després restaures, el vault es podria tornar a signar, i cada signatura en mostra més secrets. '
        'Emet-la abans.',
    'It cannot be closed yet: the spend of vault {links} is sent but does not have {conf} yet. If it dropped out of the '
    'mempool after you close, a restore would see the vault unspent, and it could be signed a second time. Come back '
    'once it is confirmed.':
        "Encara no es pot tancar: la despesa del vault {links} s'ha emès però encara no té {conf}. Si sortís del mempool "
        "després de tancar, una restauració veuria el vault sense gastar, i es podria signar una segona vegada. Torna "
        "quan estigui confirmada.",
    'It erases this wallet from this server: the records of its spends. The money does not move: it is on the chain, '
    'and all of it comes back if you import the words.':
        "Esborra aquesta cartera d'aquest servidor: els registres de les seves despeses. Els diners no es mouen: són a "
        "la cadena, i tornen tots si n'importes les paraules.",
    'Without the words you can never get it back. To confirm you have them, type three.':
        'Sense les paraules no els podràs recuperar mai. Per confirmar que les tens, escriu-ne tres.',
    'Erase the wallet from this server': "Esborra la cartera d'aquest servidor",
    'I have not written them down: show them': 'No les tinc apuntades: mostra-les',
    'A word is not the right one: nothing was erased.': "Alguna paraula no és la que toca: no s'ha esborrat res.",
    'Write them down by hand, in order, and keep them away from the computer. Whoever has them has the money.':
        "Apunta-les a mà, en ordre, i guarda-les fora de l'ordinador. Qui les tingui té els diners.",
    # opening the wallet with its words
    'Open the wallet': 'Obre la cartera',
    'Type its 12 words, by hand: do not keep them in a file to paste. This server writes them nowhere. It holds them in '
    'memory while this browser uses the wallet, and stops using them after 30 minutes unused, 8 hours after you typed '
    'them, when you lock it and when you log out. They leave its memory for good when the server restarts.':
        "Escriu-ne les 12 paraules, a mà: no les guardis en cap fitxer per enganxar-les. Aquest servidor no les escriu "
        "enlloc. Les té a la memòria mentre aquest navegador fa servir la cartera, i les deixa de fer servir després "
        "de 30 minuts sense fer-la servir, 8 hores després d'haver-les escrit, quan la bloqueges i quan tanques la "
        "sessió. Surten del tot de la seva memòria quan el servidor es reinicia.",
    'This wallet comes from an earlier version, which kept its 12 words on this server. Once you type them here, that '
    'copy is erased from this disk (not from backups of it): from then on only you have them. Type them from your '
    'paper, not from the screen: that also proves the paper is right.':
        "Aquesta cartera ve d'una versió anterior, que en guardava les 12 paraules en aquest servidor. Quan les "
        "escriguis aquí, aquesta còpia s'esborrarà d'aquest disc (no de les còpies de seguretat que en tinguis): a "
        "partir d'aleshores només les tindràs tu. Escriu-les des del paper, no des de la pantalla: així també "
        "comproves que el paper és bo.",
    'Open': 'Obre',
    'those are not the 12 words of this wallet': "aquestes no són les 12 paraules d'aquesta cartera",
    'Wallet locked: this browser no longer uses its words.':
        'Cartera bloquejada: aquest navegador ja no en fa servir les paraules.',
    'Words typed wrong {n} times in a row: this browser dropped the wallet. To open it again, type its 12 words.':
        "Paraules equivocades {n} vegades seguides: aquest navegador ha deixat la cartera. Per tornar-la a obrir, "
        "escriu-ne les 12 paraules.",
    'this folder holds two wallets: wallet.json, of these words, and a seed.json of 0.8.9 or before with other words. '
    'Nothing was changed: move seed.json away, and keep its words':
        "aquesta carpeta té dues carteres: wallet.json, d'aquestes paraules, i un seed.json de la 0.8.9 o d'abans amb "
        "unes altres paraules. No s'ha canviat res: treu seed.json d'aquí, i guarda'n les paraules",
    'a wallet with a BIP39 passphrase, which this version does not open: version 0.8.9 opens it, to send its money to '
    'a new wallet':
        "una cartera amb contrasenya BIP39, que aquesta versió no obre: la 0.8.9 l'obre, per enviar-ne els diners a una "
        "cartera nova",
    'Lock': 'Bloqueja',
    'To sign, type these three of your 12 words.': 'Per signar, escriu aquestes tres de les teves 12 paraules.',
    'A word is not the right one: nothing was signed.': "Alguna paraula no és la que toca: no s'ha signat res.",
    'A word is not the right one: nothing changed.': "Alguna paraula no és la que toca: no s'ha canviat res.",
    'To change it, open the wallet with its 12 words first.': 'Per canviar-lo, primer obre la cartera amb les 12 paraules.',
    'To change it, type these three of your 12 words.': 'Per canviar-lo, escriu aquestes tres de les teves 12 paraules.',
    # home
    'Wallet created. You can receive now.': 'Cartera creada. Ja pots rebre.',
    'Wallet restored from the words: the vaults, the balances and the spends come from the chain.':
        'Cartera restaurada a partir de les paraules: els vaults, els saldos i les despeses surten de la cadena.',
    '{n} signed spend': '{n} despesa signada',
    '{n} signed spends': '{n} despeses signades',
    '{what} not sent: see the <a href="/history">history</a>.':
        '{what} sense emetre: mira-ho a l\'<a href="/history">historial</a>.',
    '{x} of it is change': '{x} són canvi',
    'not confirmed': 'sense confirmar',
    '{n} spend in the mempool': '{n} despesa al mempool',
    '{n} spends in the mempool': '{n} despeses al mempool',
    'nothing in the mempool': 'res al mempool',
    'Confirmed balance': 'Saldo confirmat',
    'Incoming now': 'Entrant ara',
    'Outgoing now': 'Sortint ara',
    'Vaults with a balance': 'Vaults amb saldo',
    '{x} among them all': '{x} entre tots',
    'Receive': 'Rebre',
    'the address of an empty vault': "l'adreça d'un vault buit",
    'Send': 'Enviar',
    '{n} vault ready': '{n} vault a punt',
    '{n} vaults ready': '{n} vaults a punt',
    '{n} vault given': '{n} vault donat',
    '{n} vaults given': '{n} vaults donats',
    'History': 'Historial',
    '{n} movement': '{n} moviment',
    '{n} movements': '{n} moviments',
    'Block {h}, read at {time}': 'Bloc {h}, llegit a les {time}',
    'Read the chain again': 'Torna a llegir la cadena',
    # receive
    'Pay to this address from your wallet. It is <a href="/vault/{i}">vault {i}</a>: empty, with nothing on the way and '
    'never signed.':
        'Paga a aquesta adreça des de la teva cartera. És el <a href="/vault/{i}">vault {i}</a>: buit, sense res en '
        'camí i sense signar mai.',
    'address to copy': 'adreça per copiar',
    'One address, one payment. A vault can be spent only once and only with one coin: if you expect another, ask for a '
    'new address.':
        "Una adreça, un pagament. Un vault només es pot gastar un cop i només amb una moneda: si n'esperes un altre, "
        "demana una adreça nova.",
    'New address': 'Adreça nova',
    # send
    'Cannot be spent now': 'No es poden gastar ara',
    'No vault ready: it takes a vault with a confirmed payment.': 'Cap vault a punt: cal un vault amb un pagament confirmat.',
    '<b>1. Pick the vault.</b> It is spent whole: what you do not send comes back as change to a new vault.':
        '<b>1. Tria el vault.</b> Es gasta sencer: el que no enviïs torna com a canvi a un vault nou.',
    'Continue': 'Continua',
    'the amount «{amt}» is not a whole number of sats': "l'import «{amt}» no és un nombre enter de sats",
    'the amount «{amt}» is not an amount in BTC (up to 8 decimals)':
        "l'import «{amt}» no és un import en BTC (fins a 8 decimals)",
    'vault {i} cannot be spent now: {why}': 'el vault {i} no es pot gastar ara: {why}',
    'The node recommends {r} sat/vB.': 'El node recomana {r} sat/vB.',
    'The node has no estimate: on {net} 1 sat/vB is enough.': "El node no té estimació: a {net} n'hi ha prou amb 1 sat/vB.",
    'remove this address': 'treu aquesta adreça',
    'Address {n}': 'Adreça {n}',
    'Amount ({unit})': 'Import ({unit})',
    'the rest': 'la resta',
    '+ Add another address': '+ Afegeix una altra adreça',
    'Send from vault {i}': 'Enviar des del vault {i}',
    '<b>2. Addresses and amounts.</b> The vault holds <b>{x}</b>. Leave an amount blank for that address to take '
    'everything left, with no change.':
        "<b>2. Adreces i imports.</b> El vault té <b>{x}</b>. Deixa un import en blanc perquè aquella adreça "
        "s'endugui tot el que queda, sense canvi.",
    'Fee (sat/vB)': 'Comissió (sat/vB)',
    'The spend of a vault is about {n} vB.': "La despesa d'un vault fa uns {n} vB.",
    'Check': 'Comprova',
    'payment {n}': 'pagament {n}',
    'Change to a new vault': 'Canvi a un vault nou',
    'stays in the wallet, protected': 'es queda a la cartera, protegit',
    'Check the spend': 'Comprova la despesa',
    '<b>3. Review it.</b> Vault {i} holds {x}:': '<b>3. Revisa-ho.</b> El vault {i} té {x}:',
    'Fee': 'Comissió',
    '{r} sat/vB, up to {n} vB': '{r} sat/vB, fins a {n} vB',
    'Leaves the wallet': 'Surt de la cartera',
    'A vault is signed <b>only once</b>. Once signed, this spend is the only one it will have: if you do not send it, '
    'the money stays in the vault but you cannot make any other.':
        "Un vault es signa <b>un sol cop</b>. Un cop signada, aquesta despesa és l'única que tindrà: si no l'emets, els "
        "diners es queden al vault però no en podràs fer cap altra.",
    'Sign': 'Signa',
    'Edit again': 'Torna a editar',
    # vaults
    'With a balance': 'Amb saldo',
    'All': 'Tots',
    '{given}, {n} with a balance, {x} among them all.': '{given}, {n} amb saldo, {x} entre tots.',
    'No vault with a balance': 'Cap vault amb saldo',
    '<b>Changed your mind?</b> You can leave it unsent: the coins stay in this vault, safe. But this vault cannot make any other spend, as a second signature would reveal more of its secrets. Only sending this one moves them.':
        '<b>Has canviat d\'idea?</b> Pots no enviar-la: les monedes es queden en aquest vault, segures. Però aquest '
        'vault no pot fer cap altra despesa, perquè una segona signatura en revelaria més secrets. Només les pots moure '
        'enviant aquesta.',
    'A vault is used once. Give out only the addresses of vaults ready to receive: a spent vault never receives or pays again.':
        'Un vault es fa servir un sol cop. Dona només les adreces dels vaults a punt per rebre: un vault gastat no torna a '
        'rebre ni a pagar mai més.',
    '{n} conf., block {h}': '{n} conf., bloc {h}',
    'in the mempool': 'al mempool',
    'block {h}': 'bloc {h}',
    'Input': 'Entrada',
    'Output': 'Sortida',
    'Unknown output': 'Sortida desconeguda',
    'Spend signed and saved. You can send it now.': 'Despesa signada i desada. Ara la pots emetre.',
    'Spend sent: it is in the mempool now.': 'Despesa emesa: ja és al mempool.',
    'Movements': 'Moviments',
    'No movements': 'Cap moviment',
    'Send from this vault': "Envia des d'aquest vault",
    'Payments': 'Pagaments',
    '{x} to {addr}': '{x} a {addr}',
    '{x} to <a href="/vault/{v}">vault {v}</a>': '{x} al <a href="/vault/{v}">vault {v}</a>',
    'none': 'cap',
    'Signed spend': 'Despesa signada',
    'Transaction': 'Transacció',
    'Change': 'Canvi',
    'Origin': 'Origen',
    'Search': 'Cerca',
    '{n} tries, {s} s': '{n} intents, {s} s',
    'Send it now ({net})': 'Emet-la ara ({net})',
    'Transaction in hex (to send it from your own node)': 'Transacció en hex (per emetre-la des del teu node)',
    'How to recover this vault with the PQSB tools': 'Com recuperar aquest vault amb les eines de PQSB',
    'Vault {i} in the PQSB tools': 'Vault {i} a les eines de PQSB',
    'The secrets of this vault come from the 12 words and are never shown here. To get its PQSB '
    '<span class="mono">lock.json</span>, in a terminal where the wallet runs:':
        "Els secrets d'aquest vault surten de les 12 paraules i no es mostren mai aquí. Per obtenir-ne el "
        '<span class="mono">lock.json</span> de PQSB, a la terminal on corre la cartera:',
    'It writes it with permissions 600 and does not print it. It includes the signed spend, if there is one, so that the '
    'PQSB tools do not sign it again either.':
        "L'escriu amb permisos 600 i no l'imprimeix. Inclou la despesa signada, si n'hi ha, perquè les eines de PQSB "
        "tampoc el tornin a signar.",
    # history
    'Sent': 'Enviats',
    'Received': 'Rebuts',
    'All vaults': 'Tots els vaults',
    'No movements yet': 'Encara cap moviment',
    'No movements with this filter': 'Cap moviment amb aquest filtre',
    'The amount of a sending is what leaves the wallet: the payments and the fee. ↺ is the change, which stays in a new '
    'vault. Tap a row to see its details.':
        "L'import d'un enviament és el que surt de la cartera: els pagaments i la comissió. ↺ és el canvi, que es queda "
        "en un vault nou. Toca una fila per veure'n el detall.",
    'signed, not sent': 'signada, sense emetre',
    'Signed, not sent': 'Signada, sense emetre',
    'In the mempool, not confirmed': 'Al mempool, sense confirmar',
    '{n} confirmation': '{n} confirmació',
    '{n} confirmations': '{n} confirmacions',
    '{c}, block {h}': '{c}, bloc {h}',
    'Received · Vault {v}': 'Rebut · Vault {v}',
    'Sent · Vault {v}': 'Enviat · Vault {v}',
    'Unknown output · Vault {v}': 'Sortida desconeguda · Vault {v}',
    'Amount:': 'Import:',
    'To vault:': 'Al vault:',
    'Payment': 'Pagament',
    'Fee:': 'Comissió:',
    'Change:': 'Canvi:',
    '{x} to <a href="/vault/{v}">Vault {v}</a>': '{x} al <a href="/vault/{v}">Vault {v}</a>',
    'none, everything was sent': "cap, s'hi va enviar tot",
    'Output:': 'Sortida:',
    'Send it or copy its hex at vault {v} →': "Emet-la o copia'n l'hex al vault {v} →",
    'See it on mempool ↗': 'Veure a mempool ↗',
    'See vault {v} →': 'Veure el vault {v} →',
    'one click selects it whole': 'un clic la selecciona sencera',
    'State:': 'Estat:',
    'balance {x}': 'saldo {x}',
}
