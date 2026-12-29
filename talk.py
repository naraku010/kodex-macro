# -*- coding: utf-8 -*-
"""
대화창에서 지금 대화 중인 캐릭터가 누구인지 알아낸다.
화면 왼쪽 아래를 캡처해 이름 글자를 찾고, 캐릭터 28명의 이름 모양과 비교한다.
화면을 볼 뿐 게임에는 손대지 않는다.
"""
import os
from collections import namedtuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from gifts import BOND_GIFTS

HEROES = [hero for hero, *_ in BOND_GIFTS]
FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
FONTS = ("malgun.ttf", "malgunbd.ttf")  # 게임 글꼴의 굵기가 둘 사이라 함께 비교한다

SHAPE_H = 24       # 비교할 때 맞추는 글자 높이
MIN_SCORE = 0.78   # 이보다 덜 닮으면 모르는 이름으로 본다
MIN_LEAD = 0.06    # 두 번째로 닮은 이름과의 최소 차이
MIN_TEXT_H = 15    # 초상화 밑 작은 이름표 말고 대화창 제목만 보기 위한 하한

Talk = namedtuple("Talk", "hero x y h")  # 이름 글자의 왼쪽 위와 높이 (넘긴 이미지 기준)


def search_region(left, top, right, bottom):
    """게임 창에서 대화창 이름이 나올 수 있는 곳 (왼쪽 아래)"""
    w, h = right - left, bottom - top
    return left, top + int(h * 0.55), left + min(w, int(h * 0.55)), bottom


def _shape(gray):
    """글자만 잘라 높이를 맞춘 그림과 가로세로비"""
    gray = ImageOps.autocontrast(gray)
    box = gray.point(lambda v: 255 if v > 90 else 0).getbbox()
    if not box:
        return None
    gray = gray.crop(box)
    ratio = gray.width / gray.height
    size = max(4, round(SHAPE_H * ratio)), SHAPE_H
    return gray.resize(size, Image.LANCZOS).filter(ImageFilter.GaussianBlur(1.0)), ratio


def _vector(img, width):
    data = img.resize((width, SHAPE_H), Image.LANCZOS).tobytes()
    mean = sum(data) / len(data)
    data = [v - mean for v in data]
    norm = sum(v * v for v in data) ** 0.5 or 1
    return [v / norm for v in data]


def load_shapes():
    """이름 28개의 본보기 [(캐릭터, 그림, 가로세로비)]. 글꼴이 없으면 빈 목록"""
    shapes = []
    for file in FONTS:
        try:
            font = ImageFont.truetype(os.path.join(FONT_DIR, file), 60)
        except OSError:
            continue
        for hero in HEROES:
            img = Image.new("L", (360, 120), 0)
            ImageDraw.Draw(img).text((30, 20), hero, font=font, fill=255)
            shapes.append((hero, *_shape(img)))
    return shapes


def match_hero(shapes, gray):
    """(닮은 정도, 캐릭터). 확실하지 않으면 캐릭터가 None"""
    target = _shape(gray)
    if not target:
        return 0, None
    img, ratio = target
    scores = {}
    for hero, sample, sample_ratio in shapes:
        diff = abs(ratio - sample_ratio) / max(ratio, sample_ratio)
        if diff > 0.22:
            continue
        width = (img.width + sample.width) // 2
        same = sum(a * b for a, b in zip(_vector(img, width), _vector(sample, width)))
        scores[hero] = max(scores.get(hero, 0), same - diff * 0.6)
    if not scores:
        return 0, None
    ranked = sorted(((v, hero) for hero, v in scores.items()), reverse=True)
    best, hero = ranked[0]
    second = ranked[1][0] if len(ranked) > 1 else 0
    return best, hero if best >= MIN_SCORE and best - second >= MIN_LEAD else None


def _title_mask(img):
    """검은 판 위에 적힌 황갈색 글자만 흰색으로"""
    r, g, b = img.split()
    tan = ImageChops.multiply(
        ImageChops.multiply(r.point(lambda v: 255 if 75 <= v <= 190 else 0),
                            ImageChops.subtract(r, b).point(lambda v: 255 if 20 <= v <= 90 else 0)),
        ImageChops.subtract(r, g).point(lambda v: 255 if 6 <= v <= 50 else 0))
    black = img.convert("L").point(lambda v: 255 if v < 26 else 0).filter(ImageFilter.BoxBlur(18))
    return ImageChops.multiply(tan, black.point(lambda v: 255 if v > 130 else 0))


def _runs(flags, gap):
    """켜진 구간들. gap 이하로 떨어진 구간은 하나로 잇는다"""
    runs = []
    for i, on in enumerate(flags):
        if not on:
            continue
        if runs and i - runs[-1][1] <= gap:
            runs[-1][1] = i + 1
        else:
            runs.append([i, i + 1])
    return runs


def find_words(mask):
    """글자 덩어리들의 (왼쪽, 위, 오른쪽, 아래)"""
    boxes = []
    cols = mask.filter(ImageFilter.MaxFilter(3)).getprojection()[0]
    for x0, x1 in _runs(cols, 40):
        strip = mask.crop((x0, 0, x1, mask.height))
        for y0, y1 in _runs(strip.getprojection()[1], 2):
            h = y1 - y0
            if not MIN_TEXT_H <= h <= 90:
                continue
            band = strip.crop((0, y0, strip.width, y1))
            for a, b in _runs(band.getprojection()[0], int(h * 0.6)):
                if 0.5 <= (b - a) / h <= 4.5:
                    boxes.append((x0 + a, y0, x0 + b, y1))
    return boxes


def read_talk(shapes, img):
    """대화창이 떠 있으면 Talk, 아니면 None"""
    img = img.convert("RGB")
    gray = img.convert("L")
    best = None
    for box in sorted(find_words(_title_mask(img)), key=lambda b: b[1] - b[3])[:12]:
        left, top, right, bottom = box
        score, hero = match_hero(shapes, gray.crop((max(0, left - 2), max(0, top - 2), right + 2, bottom + 2)))
        if hero and (best is None or score > best[0]):
            best = score, Talk(hero, left, top, bottom - top)
    return best and best[1]
