"""pqsbw: a minimal wallet where every address is a SegWit PQSB vault, all of them derived from 12 words.

It builds on Espresso Systems' PQSB implementation (qsb2, MIT), found at PQSB_APP (see pqsbw/config.py).
"""
import sys

from .config import pqsb_app

VERSION = '0.12.0'
PQSB_APP = pqsb_app()
if PQSB_APP not in sys.path:
    sys.path.insert(0, PQSB_APP)
