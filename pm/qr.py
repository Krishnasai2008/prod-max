"""A small QR code writer: bytes, error correction level L, versions 1 to 10. Enough for an address to scan with a phone."""

# version -> (data codewords, error codewords per block, blocks)
_SIZES = {1: (19, 7, 1), 2: (34, 10, 1), 3: (55, 15, 1), 4: (80, 20, 1), 5: (108, 26, 1),
          6: (136, 18, 2), 7: (156, 20, 2), 8: (194, 24, 2), 9: (232, 30, 2), 10: (274, 18, 4)}
_ALIGN = {1: (), 2: (6, 18), 3: (6, 22), 4: (6, 26), 5: (6, 30), 6: (6, 34), 7: (6, 22, 38), 8: (6, 24, 42),
          9: (6, 26, 46), 10: (6, 28, 50)}

_EXP, _LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _EXP[_i + 255] = _x
    _LOG[_x] = _i
    _x = _x << 1 ^ (0x11D if _x & 0x80 else 0)


def _error_words(data: list[int], count: int) -> list[int]:
    """The remainder of data by the Reed-Solomon generator of that degree."""
    gen = [1]
    for i in range(count):
        gen = [a ^ (_EXP[_LOG[b] + i] if b else 0) for a, b in zip(gen + [0], [0] + gen)]
    rest = [0] * count
    for word in data:
        factor = word ^ rest[0]
        rest = rest[1:] + [0]
        if factor:
            rest = [r ^ (_EXP[_LOG[g] + _LOG[factor]] if g else 0) for r, g in zip(rest, gen[1:])]
    return rest


def _words(data: bytes, version: int) -> list[int]:
    total, per_block, blocks = _SIZES[version]
    bits = "0100" + format(len(data), "016b" if version > 9 else "08b") + "".join(format(b, "08b") for b in data)
    bits += "0" * min(4, total * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    words += [(0xEC, 0x11)[i % 2] for i in range(total - len(words))]
    short = total // blocks
    long_ones = total % blocks  # the last blocks hold one word more
    parts, at = [], 0
    for b in range(blocks):
        size = short + (b >= blocks - long_ones)
        parts.append(words[at:at + size])
        at += size
    errors = [_error_words(part, per_block) for part in parts]
    mixed = [part[i] for i in range(short + 1) for part in parts if i < len(part)]
    return mixed + [e[i] for i in range(per_block) for e in errors]


def _bch(value: int, poly: int, bits: int) -> int:
    rest = value << bits
    while rest.bit_length() > bits:
        rest ^= poly << rest.bit_length() - poly.bit_length()
    return value << bits | rest


_MASKS = (lambda r, c: (r + c) % 2, lambda r, c: r % 2, lambda r, c: c % 3, lambda r, c: (r + c) % 3,
          lambda r, c: (r // 2 + c // 3) % 2, lambda r, c: r * c % 2 + r * c % 3,
          lambda r, c: (r * c % 2 + r * c % 3) % 2, lambda r, c: ((r + c) % 2 + r * c % 3) % 2)


def _penalty(grid: list[list[bool]]) -> int:
    size, score = len(grid), 0
    for lines in (grid, list(zip(*grid))):
        for line in lines:
            text = "".join("1" if cell else "0" for cell in line)
            run = 1
            for i in range(1, size + 1):
                if i < size and text[i] == text[i - 1]:
                    run += 1
                else:
                    score += run - 2 if run >= 5 else 0
                    run = 1
            score += 40 * sum(text.startswith(p, i) for p in ("10111010000", "00001011101") for i in range(size - 10))
    score += 3 * sum(grid[r][c] == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1] for r in range(size - 1) for c in range(size - 1))
    dark = sum(map(sum, grid)) * 100 / size ** 2
    return score + int(abs(dark - 50) / 5) * 10


def matrix(text: str) -> list[list[bool]]:
    data = text.encode()
    version = next((v for v, (total, _, _) in _SIZES.items() if len(data) + (3 if v > 9 else 2) <= total), None)
    if version is None:
        raise ValueError("too long for a QR code")
    size = 17 + 4 * version
    grid: list[list[bool | None]] = [[None] * size for _ in range(size)]

    def put(r: int, c: int, dark) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = bool(dark)

    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                ring = max(abs(r - 3), abs(c - 3))
                put(top + r, left + c, ring in (0, 1, 3))
    for r in _ALIGN[version]:
        for c in _ALIGN[version]:
            if grid[r][c] is None:
                for i in range(-2, 3):
                    for j in range(-2, 3):
                        put(r + i, c + j, max(abs(i), abs(j)) != 1)
    for i in range(8, size - 8):
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    if version >= 7:
        info = _bch(version, 0x1F25, 12)
        for i in range(18):
            put(i // 3, size - 11 + i % 3, info >> i & 1)
            put(size - 11 + i % 3, i // 3, info >> i & 1)

    def with_format(cells, mask: int):
        info = _bch(0b01 << 3 | mask, 0x537, 10) ^ 0x5412
        for i in range(15):
            bit = bool(info >> i & 1)
            cells[(i if i < 6 else i + 1 if i < 8 else size - 15 + i)][8] = bit
            cells[8][(size - 1 - i if i < 8 else 7 if i == 8 else 14 - i)] = bit
        cells[size - 8][8] = True
        return cells

    with_format(grid, 0)  # reserves the cells
    bits = iter("".join(format(w, "08b") for w in _words(data, version)))
    free = []
    up, c = True, size - 1
    while c > 0:
        if c == 6:
            c -= 1
        for r in (range(size - 1, -1, -1) if up else range(size)):
            for col in (c, c - 1):
                if grid[r][col] is None:
                    grid[r][col] = next(bits, "0") == "1"
                    free.append((r, col))
        up, c = not up, c - 2
    best = None
    for n, mask in enumerate(_MASKS):
        trial = [list(row) for row in grid]
        for r, col in free:
            trial[r][col] ^= not mask(r, col)
        with_format(trial, n)
        score = _penalty(trial)
        if best is None or score < best[0]:
            best = (score, trial)
    return best[1]


def text(value: str) -> str:
    """The code for a terminal: two rows to a line, dark on light whatever the terminal's colours are."""
    grid = matrix(value)
    wide = len(grid) + 4
    rows = [[False] * wide] * 2 + [[False, False, *row, False, False] for row in grid] + [[False] * wide] * 3
    lines = []
    for r in range(0, len(rows) - 1, 2):
        cells = "".join({(1, 1): "█", (1, 0): "▀", (0, 1): "▄", (0, 0): " "}[a, b] for a, b in zip(rows[r], rows[r + 1]))
        lines.append(f"\033[30;107m{cells}\033[0m")
    return "\n".join(lines)


def svg(value: str) -> str:
    grid = matrix(value)
    size = len(grid) + 8
    cells = "".join(f"M{c + 4} {r + 4}h1v1h-1z" for r, row in enumerate(grid) for c, dark in enumerate(row) if dark)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges">'
            f'<path fill="#fff" d="M0 0h{size}v{size}H0z"/><path fill="#000" d="{cells}"/></svg>')
