"""
Píxels que descodificarà libheif, llegits de les caixes ISO-BMFF d'un HEIC (ISO/IEC 23008-12).

La mida que dona Pillow és la de la imatge ja retallada i composta, i la tria qui fa el fitxer: un retall (`clap`), una
graella, una superposició o un canal alfa poden donar 640x480 i obligar a descodificar-ne desenes de MP.
"""
from typing import Dict, Iterator, List, Tuple

# Les caixes d'una foto de mòbil en 200 rajoles ocupen uns 10 kB
META_MAX_BYTES = 1024 * 1024


def _uint(data: bytes, position: int, size: int) -> int:
    if position + size > len(data):
        raise ValueError("Caixa HEIF incompleta")
    return int.from_bytes(data[position:position + size], 'big')


def _boxes(data: bytes, strict: bool = True) -> Iterator[Tuple[bytes, bytes]]:
    """Caixes (tipus, contingut) seguides. Sense `strict` para a la primera d'incorrecta, com libheif amb el fitxer."""
    position = 0
    while position + 8 <= len(data):
        size, header = _uint(data, position, 4), 8
        if size == 1 and position + 16 <= len(data):
            size, header = _uint(data, position + 8, 8), 16
        if size < header or position + size > len(data):
            if strict:
                raise ValueError("Caixa HEIF incorrecta")
            return
        yield data[position + 4:position + 8], data[position + header:position + size]
        position += size


def _only(boxes: List[Tuple[bytes, bytes]], kind: bytes) -> bytes:
    """Contingut de l'única caixa d'aquest tipus: amb dues, no se sap quina llegirà libheif."""
    found = [content for name, content in boxes if name == kind]
    if len(found) != 1:
        raise ValueError(f"El HEIF té {len(found)} caixes {kind!r}")
    return found[0]


def _item_types(iinf: bytes) -> Dict[int, bytes]:
    types = {}
    for _, infe in _boxes(iinf[8 if iinf[0] else 6:]):
        size = 4 if infe[0] == 3 else 2
        item = _uint(infe, 4, size)
        if item in types:
            raise ValueError("Element HEIF repetit")
        types[item] = infe[6 + size:10 + size]
    return types


def _item_pixels(iprp: List[Tuple[bytes, bytes]]) -> Dict[int, int]:
    """Píxels de cada element segons la seva propietat `ispe`; libheif no en descodifica cap de més gran."""
    properties = [_uint(content, 4, 4) * _uint(content, 8, 4) if kind == b'ispe' else 0
                  for kind, content in _boxes(_only(iprp, b'ipco'))]
    pixels: Dict[int, int] = {}
    for ipma in (content for kind, content in iprp if kind == b'ipma'):
        id_size, index_size = (4 if ipma[0] else 2), (2 if ipma[3] & 1 else 1)
        position = 8
        for _ in range(_uint(ipma, 4, 4)):
            item, count = _uint(ipma, position, id_size), _uint(ipma, position + id_size, 1)
            position += id_size + 1
            for _ in range(count):
                index = _uint(ipma, position, index_size) & (0x7fff if index_size == 2 else 0x7f)
                position += index_size
                if index:
                    pixels[item] = max(pixels.get(item, 0), properties[index - 1])
    return pixels


def _references(iref: bytes) -> Iterator[Tuple[bytes, int, List[int]]]:
    size = 4 if iref[0] else 2
    for kind, content in _boxes(iref[4:]):
        yield kind, _uint(content, 0, size), [_uint(content, size + 2 + i * size, size)
                                              for i in range(_uint(content, size, 2))]


def decoded_pixels(data: bytes) -> int:
    """
    Píxels de la imatge més gran que cal descodificar per obtenir la principal. Llança `ValueError` (o `IndexError`) si
    no és una foto normal: la principal, les rajoles i les auxiliars (alfa) han de ser HEVC o una graella, i dir la mida.
    """
    top = list(_boxes(data, strict=False))
    content = _only(top, b'meta')
    if len(content) > META_MAX_BYTES or any(kind == b'mini' for kind, _ in top):
        raise ValueError("Capçalera HEIF no admesa")
    meta = list(_boxes(content[4:]))
    types, pixels = _item_types(_only(meta, b'iinf')), _item_pixels(list(_boxes(_only(meta, b'iprp'))))
    pitm = _only(meta, b'pitm')
    needed, tiles = {_uint(pitm, 4, 4 if pitm[0] else 2)}, {}
    for iref in (content for kind, content in meta if kind == b'iref'):
        for kind, item, targets in _references(iref):
            if kind == b'auxl':
                needed.add(item)
            elif kind == b'dimg' and types.get(item) == b'grid':
                tiles.setdefault(item, []).extend(targets)
    largest = 0
    for item in needed | set(tiles):
        parts = tiles.get(item, [])
        if types.get(item) not in (b'hvc1', b'grid') or any(types.get(tile) != b'hvc1' for tile in parts):
            raise ValueError("Element HEIF no admès")
        if not all(pixels.get(part) for part in [item, *parts]):
            raise ValueError("Element HEIF sense mida")
        largest = max(largest, pixels[item], sum(pixels[tile] for tile in parts))    # es descodifiquen alhora
    return largest
