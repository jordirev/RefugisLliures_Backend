import re

_PHASH_HEX = re.compile(r'^[0-9a-fA-F]{1,16}$')
PHASH_BITS = 64


def phash_hex_to_signed(value: str) -> int:
    if not isinstance(value, str):
        raise TypeError('El pHash ha de ser text hexadecimal')
    text = value.strip()
    if not _PHASH_HEX.match(text):
        raise ValueError('pHash no vàlid: calen 1-16 dígits hexadecimals')
    number = int(text, 16)
    return number - (1 << PHASH_BITS) if number >= (1 << (PHASH_BITS - 1)) else number
