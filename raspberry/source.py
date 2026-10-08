"""Fonte artificial: não usa câmera e não executa inferência de imagem."""
import struct
import zlib

LEVELS = {
    "normal": (120, 125, 130, 125),
    "subida": (120, 180, 240, 275, 290, 280, 250, 180),
    "transbordamento": (280, 300, 320, 300),
}


def level_for(scenario, index):
    sequence = LEVELS[scenario]
    return float(sequence[index % len(sequence)])


def make_image(level):
    """PNG RGB simples de um reservatório; apenas biblioteca padrão."""
    width, height = 320, 240
    surface = height - int(min(1, max(0, level / 400)) * height)
    rows = []
    for y in range(height):
        color = b"\x49\x91\xbd" if y >= surface else b"\xe8\xe5\xf0"
        rows.append(b"\x00" + color * width)

    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"tEXt", b"Source\x00synthetic-prototype")
            + chunk(b"IDAT", zlib.compress(b"".join(rows)))
            + chunk(b"IEND", b""))
