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
    'it got more than one payment: its one spend can take only one of them':
        "ha rebut més d'un pagament: la seva única despesa només en pot agafar un",
    'Exposed': 'Exposada',
    'it holds a payment its one spend does not take: this wallet cannot spend it':
        'hi ha un pagament que la seva única despesa no agafa: aquesta cartera no el pot gastar',
    # Sign clicked again while it signs
    'New address made: vault {i}. Copy it below.': 'Adreça nova feta: vault {i}. Copia-la a sota.',
    'Other addresses ready to receive:': 'Altres adreces a punt per rebre:',
    'No vault ready to receive: ask for an address in Receive': 'Cap vault a punt per rebre: demana una adreça a Rebre',
    'Show its QR code to receive': 'Mostra el seu codi QR per rebre',
    'Opening your wallet…': 'Obrint la teva cartera…',
    'Opening': 'Obrint',
    'Your wallet is being read from the chain: nothing of it was kept here. It takes some ten seconds. This page moves on by itself when it is done.':
        'La teva cartera s’està llegint de la cadena: aquí no se n’havia guardat res. Triga uns deu segons. Aquesta pàgina passa sola quan ha acabat.',
    'Signing vault {i}…': 'Signant el vault {i}…',
    'Signing': 'Signant',
    'Your spend is being signed: once is enough. It takes a few seconds, sometimes a minute. This page moves on by itself when it is done.':
        "La teva despesa s'està signant: amb un cop n'hi ha prou. Triga uns segons, de vegades un minut. Aquesta pàgina continua sola quan acabi.",
    'See how it went': 'Mira com ha anat',
    'Nothing was signed. Check the spend and sign it again.': "No s'ha signat res. Revisa la despesa i torna-la a signar.",
    # closing with spends not confirmed, and a fee under the estimate
    'The servers do not agree on today’s fee: between {a} and {b} sat/vB. The form starts with {r}.':
        "Els servidors no coincideixen en la comissió d'avui: entre {a} i {b} sat/vB. El formulari comença amb {r}.",
    'Before you close': 'Abans de tancar',
    '{n} spend is not confirmed yet': 'Hi ha {n} despesa sense confirmar',
    '{n} spends are not confirmed yet': 'Hi ha {n} despeses sense confirmar',
    'This wallet keeps nothing: closed, it forgets them. One that confirms shows again when you open the wallet. One that never does is gone, and its vault will look as if it had never been spent: signing it again, with another spend, would be a second signature.':
        "Aquesta cartera no desa res: un cop tancada, les oblida. La que es confirmi tornarà a sortir quan obris la cartera. La que no es confirmi mai es perd, i el seu vault semblarà que no s'ha gastat mai: tornar-lo a signar, amb una altra despesa, seria una segona signatura.",
    'sent, waiting in the mempool': 'enviada, esperant al mempool',
    'To be safe, open each one and copy its transaction in hex: with it, the same spend can be sent again, from any node.':
        "Per anar segur, obre cadascuna i copia'n la transacció en hex: amb això, la mateixa despesa es pot tornar a enviar, des de qualsevol node.",
    'Back to the wallet': 'Torna a la cartera',
    'Close anyway': 'Tanca igualment',
    'This fee is under today’s estimate, {r} sat/vB: the spend may take long to confirm, or never do. This wallet keeps nothing, and a vault cannot be signed again with a higher fee: once signed, copy its transaction in hex from the vault’s page, to send the same spend again if it is dropped.':
        "Aquesta comissió és per sota de l'estimació d'avui, {r} sat/vB: la despesa pot trigar molt a confirmar-se, o no fer-ho mai. Aquesta cartera no desa res, i un vault no es pot tornar a signar amb més comissió: un cop signada, copia'n la transacció en hex de la pàgina del vault, per tornar a enviar la mateixa despesa si la descarten.",
    # the fingerprint of a wallet
    'The fingerprint of this wallet: the same 12 words always show the same one. If it is not the one you wrote down, a word is wrong: close it and type them again.':
        "L'empremta d'aquesta cartera: les mateixes 12 paraules donen sempre la mateixa. Si no és la que vas apuntar, hi ha una paraula malament: tanca-la i torna-les a escriure.",
    'Fingerprint of this wallet': "Empremta d'aquesta cartera",
    'Write it down next to the words. It is no secret. Every time you open the wallet it shows at the top: if you see another one, a word was typed wrong.':
        "Apunta-la al costat de les paraules. No és cap secret. Cada cop que obris la cartera surt a dalt: si en veus una altra, has escrit malament alguna paraula.",
    'This wallet has never received anything. If you expected money here, a word may be wrong: is <b class="mono">{fp}</b> the fingerprint you wrote down?':
        'Aquesta cartera no ha rebut mai res. Si hi esperaves diners, potser hi ha una paraula malament: <b class="mono">{fp}</b> és l\'empremta que vas apuntar?',
    # money that cannot be spent, and a vault paid more than once
    '{x} of it cannot be spent': '{x} no es poden gastar',
    'paid {n} times: only one payment can be spent, {x} stay':
        "pagat {n} cops: només se'n pot gastar un pagament, {x} s'hi queden",
    'Payment of {when}': 'Pagament del {when}',
    'Which payment to spend': 'Quin pagament vols gastar',
    'This vault was paid {n} times, and a vault can be signed only once: its spend takes one payment. The others stay in the vault for good: this wallet cannot spend them.':
        "Aquest vault ha rebut {n} pagaments, i un vault només es pot signar un cop: la despesa n'agafa un. Els altres es queden al vault per sempre: aquesta cartera no els pot gastar.",
    '{n} more payment is not confirmed yet: it cannot be picked.': 'Hi ha {n} pagament més sense confirmar: encara no es pot triar.',
    '{n} more payments are not confirmed yet: they cannot be picked.': 'Hi ha {n} pagaments més sense confirmar: encara no es poden triar.',
    '<b>2. Addresses and amounts.</b> Leave an amount blank for that address to take everything left of the payment you pick, with no change.':
        "<b>2. Adreces i imports.</b> Deixa un import en blanc perquè aquella adreça s'endugui tot el que quedi del pagament que triïs, sense canvi.",
    'Where it goes': 'On va',
    'Stays in vault {i}': 'Es queda al vault {i}',
    'its other payments: they cannot be spent': 'els altres pagaments: no es poden gastar',
    'I understand that the other {x} of vault {i} stay there and this wallet cannot spend them.':
        "Entenc que els altres {x} del vault {i} s'hi queden i que aquesta cartera no els pot gastar.",
    '<b>3. Review it.</b> The payment you picked of vault {i} holds {x}:':
        '<b>3. Revisa-ho.</b> El pagament que has triat del vault {i} té {x}:',
    'Send one of its payments': 'Envia un dels seus pagaments',
    'ALERT': 'ALERTA',
    'spent by a transaction other than the one this wallet signed':
        'gastat per una transacció diferent de la que aquesta cartera va signar',
    'Spent elsewhere': 'Gastada fora',
    'Unused': 'Lliure',
    'never given': 'mai donada',
    # where a spend this copy did not sign comes from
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
    'Network and chain server': 'Xarxa i servidor de la cadena',
    'Another server': 'Un altre servidor',
    'its address, or one of your own': "la seva adreça, o un de teu",
    'Pick the network and, under it, where its chain is read from. The same words open another wallet on each network.':
        "Tria la xarxa i, a sota, d'on se'n llegeix la cadena. Les mateixes paraules obren una altra cartera a cada xarxa.",
    'Changing the network goes back to the first page.': 'Canviar de xarxa torna a la portada.',
    'a private test chain of this machine, with coins made on demand':
        "una cadena de proves privada d'aquesta màquina, amb monedes fetes quan cal",
    'the public test network: its coins have no value': 'la xarxa de proves pública: les seves monedes no tenen valor',
    'This server offers only {net}: PQSBW_NETWORKS says which networks it offers.':
        'Aquest servidor només ofereix {net}: PQSBW_NETWORKS diu quines xarxes ofereix.',
    'whole numbers: 100,000,000 make a bitcoin': 'nombres enters: 100.000.000 fan un bitcoin',
    'bitcoins, with 8 decimals': 'bitcoins, amb 8 decimals',
    'Preferences saved.': 'Preferències desades.',
    'Wallet': 'Cartera',
    'Language': 'Idioma',
    'Unit': 'Unitat',
    'Fees are always in sat/vB.': 'Les comissions sempre van en sat/vB.',
    'Save': 'Desa',
    'Connect': 'Connecta',
    'Connected: it reads the chain from {where}.': 'Connectada: ara llegeix la cadena des de: {where}.',
    'Not the default: it reads the {net} chain from {where}, as picked in Preferences.':
        'No és la de per defecte: llegeix la cadena de {net} des de {where}, com s’ha triat a Preferències.',
    ' Before signing, the wallet asks nobody else about the coin.':
        ' Abans de signar, la cartera no ho pregunta a ningú més.',
    'Over plain http:// only a server on this machine, on your own network or on Tor (.onion) is read: anyone in between could change what it says. Use https://.':
        'Per http:// sense xifrar només es llegeix un servidor d’aquesta màquina, de la teva xarxa o de Tor (.onion): qui sigui pel mig podria canviar el que diu. Fes servir https://.',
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
    'This wallet reads the chain from a source of your own, which sees nothing; a link to mempool.space tells mempool.space which transaction you look at.':
        "Aquesta cartera llegeix la cadena d'una font teva, que no veu res; un enllaç a mempool.space li diu quina transacció mires.",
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
    'The node is still syncing (block {h} of {all}): the balances may be behind.':
        "El node encara s'està sincronitzant (bloc {h} de {all}): els saldos poden anar endarrerits.",
    'New wallet': 'Cartera nova',
    '12 new words to write down': '12 paraules noves per apuntar',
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
    'The 12 words': 'Les 12 paraules',
    'First block to read': 'Primer bloc que cal llegir',
    'If you know the block of when you made it, put it in: reading will be faster.':
        "Si saps el bloc de quan la vas crear, posa'l: la lectura anirà més de pressa.",
    'the first block must be a number between {a} and {b}': 'el primer bloc ha de ser un nombre entre {a} i {b}',
    # closing
    'Close the wallet': 'Tanca la cartera',
    # opening the wallet with its words
    'Open': 'Obre',
    'Words typed wrong {n} times in a row: the wallet was closed. To open it again, type its 12 words.':
        "Paraules equivocades {n} vegades seguides: la cartera s'ha tancat. Per tornar-la a obrir, "
        "escriu-ne les 12 paraules.",
    'To sign, type these three of your 12 words.': 'Per signar, escriu aquestes tres de les teves 12 paraules.',
    'A word is not the right one: nothing was signed.': "Alguna paraula no és la que toca: no s'ha signat res.",
    # home
    'Wallet created. You can receive now.': 'Cartera creada. Ja pots rebre.',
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
    'New': 'Nova',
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
    'Edit again': 'Torna a editar',
    # vaults
    'With a balance': 'Amb saldo',
    'All': 'Tots',
    '{given}, {n} with a balance, {x} among them all.': '{given}, {n} amb saldo, {x} entre tots.',
    'No vault with a balance': 'Cap vault amb saldo',
    'A vault is used once. Give out only the addresses of vaults ready to receive: a spent vault never receives or pays again.':
        'Un vault es fa servir un sol cop. Dona només les adreces dels vaults a punt per rebre: un vault gastat no torna a '
        'rebre ni a pagar mai més.',
    '{n} conf., block {h}': '{n} conf., bloc {h}',
    'in the mempool': 'al mempool',
    'block {h}': 'bloc {h}',
    'Input': 'Entrada',
    'Output': 'Sortida',
    'Unknown output': 'Sortida desconeguda',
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
    # 0.10.0: no wallet on the server
    'Close':
        'Tanca',
    'Open a wallet':
        'Obre una cartera',
    'Changing the network closes the wallet.':
        'Canviar de xarxa tanca la cartera.',
    'It is the server of this page, for every wallet of {net}: whoever can open this page can change it.':
        "És el servidor d'aquesta pàgina, per a totes les carteres de {net}: qualsevol que pugui obrir aquesta pàgina el pot canviar.",
    'Spend signed, but it could not be sent: {why}. Send it again below, or from your own node.':
        "Despesa signada, però no s'ha pogut enviar: {why}. Torna-la a enviar aquí sota, o des del teu node.",
    'Spend signed. You can send it now.':
        'Despesa signada. Ara la pots emetre.',
    'The node is still syncing: block {h} of {all}. Wait for it before you open a wallet.':
        "El node encara s'està sincronitzant: bloc {h} de {all}. Espera't abans d'obrir una cartera.",
    'This browser forgets everything. To come back, type the 12 words, or make a new wallet.':
        'Aquest navegador ho oblida tot. Per tornar-hi, escriu les 12 paraules, o fes una cartera nova.',
    'Type your 12 words, by hand. The wallet is read from the chain, and this server keeps nothing of it: it forgets it when you close it, or after 30 minutes unused.':
        "Escriu les teves 12 paraules, a mà. La cartera es llegeix de la cadena, i aquest servidor no en guarda res: l'oblida quan la tanques, o després de 30 minuts sense fer-la servir.",
    'Wallet closed: this browser forgot everything.':
        'Cartera tancada: aquest navegador ho ha oblidat tot.',
    'Write down too the block it starts at, {h}. Typing it when you open the wallet makes reading the chain faster; without it, the wallet still opens.':
        "Apunta també el bloc on comença, el {h}. Si l'escrius quan obres la cartera, llegeix la cadena més de pressa; sense, també s'obre.",
    'read from the chain when the wallet opened: it was already there, and only the one with the words can spend a vault':
        'llegida de la cadena en obrir la cartera: ja hi era, i només qui té les paraules pot gastar un vault',
    'spent, after the wallet opened, by a transaction this copy did not sign. If you did not make it from another copy of the wallet, someone else has your words':
        "gastat, després d'obrir la cartera, per una transacció que aquesta còpia no va signar. Si no la vas fer tu des d'una altra còpia de la cartera, algú més té les teves paraules",
    '<b>Changed your mind?</b> You can leave it unsent: the coins stay in this vault. While the wallet is open, this vault makes no other spend, as a second signature would reveal more of its secrets. But this spend is kept only while the wallet is open: leave it without sending it, and it is forgotten.':
        "<b>Has canviat d'idea?</b> Pots no enviar-la: les monedes es queden en aquest vault. Mentre la cartera és oberta, aquest vault no fa cap altra despesa, perquè una segona signatura en revelaria més secrets. Però aquesta despesa només es guarda mentre la cartera és oberta: si la tanques sense enviar-la, s'oblida.",
    'Welcome to the PQSB wallet':
        'Et donem la benvinguda a la cartera PQSB',
    'A simple Bitcoin wallet, protected against quantum computers.':
        'Una cartera de Bitcoin senzilla, protegida contra els ordinadors quàntics.',
    'Create a new wallet':
        'Crea una cartera nova',
    'with your 12 words':
        'amb les teves 12 paraules',
}
