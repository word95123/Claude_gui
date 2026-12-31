"""產生 QR code (SVG)。只支援這裡需要的範圍：byte 模式、錯誤修正等級 L、版本 1~5 (最多 106 bytes)。"""

# 版本 → (資料碼字數, 錯誤修正碼字數)；等級 L 在版本 1~5 都只有一個區塊
SIZES = {1: (19, 7), 2: (34, 10), 3: (55, 15), 4: (80, 20), 5: (108, 26)}
MASKS = [
    lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0, lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0, lambda r, c: r * c % 2 + r * c % 3 == 0,
    lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0, lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0]


def _gf_tables():
    exp, log, x = [0] * 512, [0] * 256, 1
    for i in range(255):
        exp[i], log[x] = x, i
        x = x << 1 ^ (0x11d if x & 128 else 0)
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    return exp, log


EXP, LOG = _gf_tables()


def _ecc(data, n):
    gen = [1]
    for i in range(n):         # 乘上 (x - 2^i)
        gen = [a ^ b for a, b in zip(gen + [0], [0] + [EXP[LOG[g] + i] if g else 0 for g in gen])]
    rem = list(data) + [0] * n
    for i in range(len(data)):
        if rem[i]:
            f = LOG[rem[i]]
            for j, g in enumerate(gen):
                if g:
                    rem[i + j] ^= EXP[LOG[g] + f]
    return rem[len(data):]


def _codewords(data):
    for version, (cap, ec) in SIZES.items():
        if len(data) + 2 <= cap:
            break
    else:
        raise ValueError("內容太長，無法產生 QR code")
    bits = "0100" + format(len(data), "08b") + "".join(format(b, "08b") for b in data)
    bits += "0" * min(4, cap * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    words += [(0xEC, 0x11)[i % 2] for i in range(cap - len(words))]
    return version, words + _ecc(words, ec)


def _penalty(m):
    n, score = len(m), 0
    for grid in (m, [list(r) for r in zip(*m)]):
        for row in grid:
            run = 1
            for i in range(1, n + 1):
                if i < n and row[i] == row[i - 1]:
                    run += 1
                else:
                    score += run - 2 if run >= 5 else 0
                    run = 1
            s = "".join(map(str, row))
            score += 40 * sum(s.startswith(p, i) for i in range(n - 10) for p in ("10111010000", "00001011101"))
    score += 3 * sum(m[r][c] == m[r + 1][c] == m[r][c + 1] == m[r + 1][c + 1] for r in range(n - 1) for c in range(n - 1))
    return score + 10 * int(abs(sum(map(sum, m)) * 20 / (n * n) - 10))


def matrix(text):
    """回傳 0/1 的二維清單 (1 = 深色)，不含外圍留白"""
    version, words = _codewords(text.encode("utf-8"))
    n = 17 + 4 * version
    m, fixed = [[0] * n for _ in range(n)], [[False] * n for _ in range(n)]

    def put(r, c, v):
        if 0 <= r < n and 0 <= c < n:
            m[r][c], fixed[r][c] = int(v), True
    for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):      # 三個定位圖案 (含白邊)
        for r in range(-1, 8):
            for c in range(-1, 8):
                d = max(abs(r - 3), abs(c - 3))
                put(r0 + r, c0 + c, d in (0, 1, 3))
    if version > 1:                                      # 右下角的校正圖案
        for r in range(-2, 3):
            for c in range(-2, 3):
                put(n - 7 + r, n - 7 + c, max(abs(r), abs(c)) != 1)
    for i in range(8, n - 8):                            # 時序線
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)

    def fmt(mask):                                       # 格式資訊：等級 L = 01
        v = 1 << 3 | mask
        rem = v << 10
        for i in range(14, 9, -1):
            if rem >> i & 1:
                rem ^= 0x537 << (i - 10)
        bits = (v << 10 | rem) ^ 0x5412
        for i in range(15):
            b = bits >> i & 1
            put(*((i, 8) if i < 6 else (i + 1, 8) if i < 8 else (n - 15 + i, 8)), b)
            put(*((8, n - 1 - i) if i < 8 else (8, 7) if i == 8 else (8, 14 - i)), b)
        put(n - 8, 8, 1)
    fmt(0)
    bits = "".join(format(w, "08b") for w in words) + "0" * 7
    cells, col, up = [], n - 1, True
    while col > 0:
        col -= col == 6
        for r in (range(n - 1, -1, -1) if up else range(n)):
            cells += [(r, c) for c in (col, col - 1) if not fixed[r][c]]
        col, up = col - 2, not up
    best = None
    for k, mask in enumerate(MASKS):
        for (r, c), b in zip(cells, bits):
            m[r][c] = int(b) ^ mask(r, c)
        fmt(k)
        score = _penalty(m)
        if best is None or score < best[0]:
            best = score, [row[:] for row in m]
    return best[1]


def svg(text):
    m = matrix(text)
    n = len(m) + 8                                       # 四周各留 4 格白邊
    path = "".join("M%d %dh1v1h-1z" % (c + 4, r + 4) for r, row in enumerate(m) for c, v in enumerate(row) if v)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" shape-rendering="crispEdges">'
            '<path fill="#fff" d="M0 0h%dv%dH0z"/><path fill="#000" d="%s"/></svg>' % (n, n, n, n, path))
