# -*- coding: utf-8 -*-
"""
게임의 '착용 장비 슬롯 설정' 창이 화면 어디에 있고 칸마다 무엇이 선택돼 있는지 알아낸다.
선택된 칸의 파란 글자는 일정한 간격의 격자(정령합성·접두·접미 × 1·2번)에 놓이므로
그 격자를 찾는다. 화면을 볼 뿐 게임에는 손대지 않는다.
"""
import re
from collections import namedtuple

from PIL import Image, ImageChops, ImageFilter

# 줄 간격을 1로 본 칸 가운데의 가로 위치: 정령합성 1·2, 접두 1·2, 접미 1·2
COLUMNS = (0.0, 3.37, 7.20, 10.56, 14.43, 17.80)
CELL_W, CELL_H = 3.3, 0.66
MAX_ROWS = 16
MIN_ROWS = 8
VIEW_H = 840     # 이 높이로 줄여서 찾는다
TOL = 0.2  # 격자에서 벗어나도 되는 정도 (줄 간격 기준)

# x, y: 첫 줄 첫 칸의 가운데 / pitch: 줄 간격 / picks: 줄마다 [정령, 접두, 접미] = 1 | 2 | None
Grid = namedtuple("Grid", "x y pitch picks")

_ON = re.compile(rb"\xff+")


def _blue_text(img):
    """선택된 칸의 파르스름한 글자만 흰색으로"""
    r, g, b = img.split()
    mask = ImageChops.multiply(b.point(lambda v: 255 if v > 105 else 0),
                               ImageChops.subtract(b, r).point(lambda v: 255 if v > 28 else 0))
    return ImageChops.multiply(mask, ImageChops.subtract(r, g).point(lambda v: 255 if v < 8 else 0))


def _words(mask, gap):
    """가까운 글자를 이은 덩어리들의 (가운데 x, 가운데 y)"""
    w, h = mask.size
    data = mask.filter(ImageFilter.MaxFilter(3)).tobytes()
    parent, boxes, above = [], [], []

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for y in range(h):
        runs = []
        for m in _ON.finditer(data, y * w, (y + 1) * w):
            a, b = m.start() - y * w, m.end() - y * w
            if runs and a - runs[-1][1] <= gap:
                runs[-1][1] = b
            else:
                runs.append([a, b, -1])
        i = 0
        for run in runs:
            while i < len(above) and above[i][1] <= run[0]:
                i += 1
            j = i
            while j < len(above) and above[j][0] < run[1]:
                k = root(above[j][2])
                if run[2] < 0:
                    run[2] = k
                elif k != run[2]:
                    parent[k] = run[2]
                    p, q = boxes[k], boxes[run[2]]
                    boxes[run[2]] = [min(p[0], q[0]), min(p[1], q[1]), max(p[2], q[2]), max(p[3], q[3])]
                j += 1
            if run[2] < 0:
                run[2] = len(parent)
                parent.append(run[2])
                boxes.append([run[0], y, run[1], y + 1])
            else:
                box = boxes[run[2]]
                boxes[run[2]] = [min(box[0], run[0]), box[1], max(box[2], run[1]), y + 1]
        above = runs
    return [((x0 + x1) / 2, (y0 + y1) / 2) for i, (x0, y0, x1, y1) in enumerate(boxes)
            if parent[i] == i and 5 <= y1 - y0 <= 40 and 1.2 <= (x1 - x0) / (y1 - y0) <= 12]


def _column_pitch(ys, lo, hi):
    """한 열에 놓인 글자들의 (맞은 개수, 줄 간격, 기준 y)"""
    best = 0, 0, 0
    pitch = hi
    while pitch >= lo:
        for y0 in ys:
            hit = len({round((y - y0) / pitch) for y in ys
                       if abs((y - y0) / pitch - round((y - y0) / pitch)) < 0.1})
            if hit > best[0]:  # 큰 간격부터 보므로 약수 간격은 뽑히지 않는다
                best = hit, pitch, y0
        pitch -= 0.15
    return best


def _fit(words, x, y, pitch):
    """격자에 놓인 글자 {(줄, 열): 글자}. 줄 번호는 음수일 수 있다"""
    nodes = {}
    for word in words:
        row = round((word[1] - y) / pitch)
        if abs(row) >= MAX_ROWS or abs((word[1] - y) / pitch - row) > TOL:
            continue
        at = (word[0] - x) / pitch
        for col, offset in enumerate(COLUMNS):
            if abs(at - offset) <= TOL:
                nodes[row, col] = word
    return nodes


def _refine(nodes, pitch):
    """놓인 글자들에 가장 잘 맞는 원점과 줄 간격 (최소제곱)"""
    n = len(nodes)
    rows = [row for row, _ in nodes]
    mean_row = sum(rows) / n
    mean_y = sum(word[1] for word in nodes.values()) / n
    spread = sum((row - mean_row) ** 2 for row in rows)
    if spread:
        pitch = sum((row - mean_row) * (word[1] - mean_y) for (row, _), word in nodes.items()) / spread
    x = sum(word[0] - COLUMNS[col] * pitch for (_, col), word in nodes.items()) / n
    return x, mean_y - mean_row * pitch, pitch


def _find_grid(words, height):
    lo, hi = max(12.0, height * 0.014), max(24.0, height * 0.05)
    columns = []
    for x, _ in words:
        ys = [w[1] for w in words if abs(w[0] - x) <= lo * 0.15]
        if len(ys) >= 6:
            columns.append((len(ys), x, ys))
    columns.sort(key=lambda c: -c[0])
    best, tried = {}, []
    for _, x, ys in columns:
        if any(abs(x - t) <= lo * 0.3 for t in tried):
            continue
        tried.append(x)
        if len(tried) > 6:
            break
        hit, pitch, y = _column_pitch(ys[:60], lo, hi)
        if hit < 5:
            continue
        for offset in COLUMNS:
            nodes = _fit(words, x - offset * pitch, y, pitch)
            if len(nodes) > len(best):
                best, at = nodes, (x - offset * pitch, y, pitch)
    if len(best) < MIN_ROWS * 2:
        return None
    for _ in range(2):
        at = _refine(best, at[2])
        best = _fit(words, *at)
        if len(best) < MIN_ROWS * 2:
            return None
    x, y, pitch = at
    # 줄마다 접두·접미가 하나씩은 있으므로 글자가 둘 이상인 줄만 창의 줄로 본다
    count = {}
    for row, _ in best:
        count[row] = count.get(row, 0) + 1
    # 위쪽 '착용 1~6' 탭처럼 떨어져서 우연히 격자에 맞은 글자는 버린다
    runs = []
    for row in sorted(row for row, n in count.items() if n >= 2):
        if runs and row - runs[-1][-1] == 1:
            runs[-1].append(row)
        else:
            runs.append([row])
    rows = max(runs, key=len, default=[])
    if len(rows) < MIN_ROWS or rows[-1] - rows[0] >= MAX_ROWS:
        return None
    picks = []
    for row in range(rows[0], rows[-1] + 1):
        pick = []
        for part in range(3):
            one, two = (row, part * 2) in best, (row, part * 2 + 1) in best
            pick.append(None if one == two else 1 if one else 2)
        picks.append(pick)
    return Grid(x, y + rows[0] * pitch, pitch, picks)


def read_slots(img, height=None):
    """슬롯 설정 창이 보이면 Grid, 아니면 None. height: 게임 창 높이 (일부만 넘길 때)"""
    height = height or img.height
    img = img.convert("RGB")
    # 큰 화면은 같은 높이로 줄여서 본다. 창이 작게 설정돼 안 보이면 덜 줄여서 다시 본다
    for target in (VIEW_H, VIEW_H * 1.5):
        scale = min(1.0, target / height)
        view = img if scale == 1 else img.resize(
            (max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.HAMMING)
        grid = _read(view, height * scale)
        if grid:
            return Grid(grid.x / scale, grid.y / scale, grid.pitch / scale, grid.picks)
        if scale == 1:
            break
    return None


def _read(img, height):
    mask = _blue_text(img)
    best = None
    for gap in (0.006, 0.009):  # 띄어쓰기가 있는 이름을 한 덩어리로 잇는 거리
        grid = _find_grid(_words(mask, max(3, round(height * gap))), height)
        if grid and (best is None or _filled(grid) > _filled(best)):
            best = grid
    return best


def _filled(grid):
    return sum(pick is not None for row in grid.picks for pick in row)


def cell_box(grid, row, part, no):
    """칸의 (왼쪽, 위, 오른쪽, 아래)"""
    cx = grid.x + COLUMNS[part * 2 + no - 1] * grid.pitch
    cy = grid.y + row * grid.pitch
    w, h = CELL_W * grid.pitch / 2, CELL_H * grid.pitch / 2
    return round(cx - w), round(cy - h), round(cx + w), round(cy + h)


def match_rows(grid, rows):
    """화면의 줄 ↔ API 줄. 장비가 다르면 None"""
    best = None
    for target in ([r for r in rows if r["equipped"]], rows):
        if len(target) != len(grid.picks):
            continue
        wrong = 0
        for seen, row in zip(grid.picks, target):
            for pick, part in zip(seen, row["parts"]):
                if pick and not (part and part["labels"][pick - 1]):
                    wrong += 1  # API에는 비어 있는 칸이 화면에서는 선택돼 있다
        if best is None or wrong < best[0]:
            best = wrong, target
    return best[1] if best and best[0] <= 2 else None
