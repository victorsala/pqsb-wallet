"""pqsbw: a minimal wallet where every address is a SegWit PQSB vault, all of them derived from 12 words.

It builds on Espresso Systems' PQSB implementation (qsb2, MIT), found at PQSB_APP (see pqsbw/config.py).
"""
import hashlib
import os
import sys

from .config import pqsb_app

VERSION = '0.12.14'
PQSB_COMMIT = '3580b122962cca4089b92ae11cbd0ab1791682c5'    # the commit of Espresso's PQSB that qsb2.sha256 is of
PQSB_APP = pqsb_app()
if PQSB_APP not in sys.path:
    sys.path.append(PQSB_APP)               # last: nothing of PQSB's folder comes before Python's own modules


def qsb2_changed():
    """What of Espresso's qsb2 is not what this version was checked with: [text], empty if all is. The files the
    wallet loads are listed with their sha256 in pqsbw/qsb2.sha256 (as `sha256sum` writes them, from PQSB_APP, at
    PQSB_COMMIT); the tests' vectors watch the derivation, and this the code that signs and checks. __main__ refuses
    to run on a changed one, unless PQSBW_QSB2_ANY is set (to try a newer PQSB: then make the list again)."""
    out = []
    with open(os.path.join(os.path.dirname(__file__), 'qsb2.sha256')) as f:
        for want, name in (line.split() for line in f if line.strip()):
            try:
                with open(os.path.join(PQSB_APP, name), 'rb') as g:
                    if hashlib.sha256(g.read()).hexdigest() != want:
                        out.append(f'{name} is not the one of PQSB {PQSB_COMMIT[:7]}')
            except OSError:
                out.append(f'{name} is not there')
    try:
        import qsb2
        if os.path.realpath(os.path.dirname(qsb2.__file__)) != os.path.realpath(os.path.join(PQSB_APP, 'qsb2')):
            out.append(f'Python loads qsb2 from {os.path.dirname(qsb2.__file__)}, not from {PQSB_APP}')
    except ImportError:
        pass                                # none at all: the files above say so
    return out
