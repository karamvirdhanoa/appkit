"""The home-screen icon and the manifest (BR2.8, BR2.9, design-system-mapping.md).

A rounded square in the app's accent colour with the app's `icon_letter` drawn on
it in the page colour, from a built-in table of letter shapes (A to Z, 5 by 7
squares). The picture is drawn here in code, so there's no image file to add and
nothing is downloaded from elsewhere. Colours come only from the design-token table.
"""

import json
import struct
import zlib

from appkit.core.identity import identity
from appkit.core.tokens import PAGE_BACKGROUND, accent, rgb

PNG_SIZE = 180
VIEW_SIZE = 180
CORNER = 40
# Each letter is 5 squares wide and 7 high; each square is 14 of the 180 units.
CELL = 14
COLUMNS, ROWS = 5, 7
LEFT = (VIEW_SIZE - COLUMNS * CELL) // 2
TOP = (VIEW_SIZE - ROWS * CELL) // 2

# "#" is a drawn square. Plain block capitals, readable at home-screen size.
LETTERS = {
    "A": (".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "B": ("####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."),
    "C": (".####", "#....", "#....", "#....", "#....", "#....", ".####"),
    "D": ("####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."),
    "E": ("#####", "#....", "#....", "####.", "#....", "#....", "#####"),
    "F": ("#####", "#....", "#....", "####.", "#....", "#....", "#...."),
    "G": (".####", "#....", "#....", "#.###", "#...#", "#...#", ".####"),
    "H": ("#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "I": ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "#####"),
    "J": ("..###", "...#.", "...#.", "...#.", "...#.", "#..#.", ".##.."),
    "K": ("#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"),
    "L": ("#....", "#....", "#....", "#....", "#....", "#....", "#####"),
    "M": ("#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"),
    "N": ("#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"),
    "O": (".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "P": ("####.", "#...#", "#...#", "####.", "#....", "#....", "#...."),
    "Q": (".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"),
    "R": ("####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"),
    "S": (".####", "#....", "#....", ".###.", "....#", "....#", "####."),
    "T": ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."),
    "U": ("#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "V": ("#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."),
    "W": ("#...#", "#...#", "#...#", "#.#.#", "#.#.#", "#.#.#", ".#.#."),
    "X": ("#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"),
    "Y": ("#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."),
    "Z": ("#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"),
}


def letter_cells(letter):
    """The (column, row) squares drawn for `letter`."""
    shape = LETTERS[letter]
    return [
        (column, row)
        for row, line in enumerate(shape)
        for column, mark in enumerate(line)
        if mark == "#"
    ]


def _colours(app):
    return accent(app.accent_colour).light, PAGE_BACKGROUND


def icon_svg(app=None):
    """The icon as an SVG drawing: the rounded square and the letter's squares."""
    app = app or identity()
    background, letter_colour = _colours(app)
    squares = "".join(
        f"M{LEFT + column * CELL} {TOP + row * CELL}h{CELL}v{CELL}h-{CELL}z"
        for column, row in letter_cells(app.icon_letter)
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {VIEW_SIZE} {VIEW_SIZE}">'
        f'<rect width="{VIEW_SIZE}" height="{VIEW_SIZE}" rx="{CORNER}" fill="{background}"/>'
        f'<path d="{squares}" fill="{letter_colour}"/>'
        "</svg>"
    )


def manifest_text(start_address, icon_addresses, app=None):
    """The home-screen settings: the app's name, the icons, a full-screen window."""
    app = app or identity()
    svg_address, png_address = icon_addresses
    manifest = {
        "name": app.app_name,
        "short_name": app.app_name,
        "start_url": start_address,
        "scope": start_address,
        "display": "standalone",
        "background_color": PAGE_BACKGROUND,
        "theme_color": PAGE_BACKGROUND,
        "icons": [
            {"src": svg_address, "sizes": "any", "type": "image/svg+xml"},
            {"src": png_address, "sizes": f"{PNG_SIZE}x{PNG_SIZE}", "type": "image/png"},
        ],
    }
    return json.dumps(manifest)


def _pixel(x, y, size, cells, background, letter_colour):
    """The colour of one pixel: a rounded square with the letter's squares on it."""
    scale = size / VIEW_SIZE
    radius = CORNER * scale
    # Outside the rounded corners stays see-through.
    corner_x = min(max(x + 0.5, radius), size - radius)
    corner_y = min(max(y + 0.5, radius), size - radius)
    if (x + 0.5 - corner_x) ** 2 + (y + 0.5 - corner_y) ** 2 > radius**2:
        return (0, 0, 0, 0)
    view_x, view_y = (x + 0.5) / scale, (y + 0.5) / scale
    column, row = (view_x - LEFT) // CELL, (view_y - TOP) // CELL
    if (column, row) in cells:
        return (*letter_colour, 255)
    return (*background, 255)


def _chunk(kind, data):
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))


def icon_png(app=None, size=PNG_SIZE):
    """The icon as PNG bytes, for phones that don't take the drawing (such as iPhones)."""
    app = app or identity()
    background, letter_colour = (rgb(colour) for colour in _colours(app))
    cells = {(float(column), float(row)) for column, row in letter_cells(app.icon_letter)}
    rows = bytearray()
    for y in range(size):
        rows.append(0)  # no filter on this row
        for x in range(size):
            rows.extend(_pixel(x, y, size, cells, background, letter_colour))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + _chunk(b"IEND", b"")
    )
