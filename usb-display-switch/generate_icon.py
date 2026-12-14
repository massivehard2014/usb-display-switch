#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""纯标准库生成 app.ico: 显示器 + 左右切换箭头。无需 Pillow。"""

import struct
import zlib

SIZES = [16, 24, 32, 48, 64, 128, 256]
SS = 4  # 超采样倍率

BG = (41, 98, 214)        # 圆角背景蓝
FRAME = (18, 46, 112)     # 显示器边框深蓝
SCREEN = (244, 248, 255)  # 屏幕浅色
ARROW = (255, 138, 42)    # 切换箭头橙
STAND = (18, 46, 112)


def in_round_rect(x, y, x0, y0, x1, y1, r):
    if not (x0 <= x <= x1 and y0 <= y <= y1):
        return False
    cx = min(max(x, x0 + r), x1 - r)
    cy = min(max(y, y0 + r), y1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def pixel_color(u, v):
    """u,v 为 0..1 归一化坐标, 返回 RGB 或 None(透明)。"""
    # 背景圆角
    if not in_round_rect(u, v, 0.03, 0.03, 0.97, 0.97, 0.20):
        return None
    color = BG

    # 底座
    if 0.470 <= u <= 0.530 and 0.635 <= v <= 0.780:
        color = STAND
    if 0.350 <= u <= 0.650 and 0.780 <= v <= 0.838:
        color = STAND

    # 显示器外框
    if in_round_rect(u, v, 0.135, 0.165, 0.865, 0.660, 0.045):
        color = FRAME
        # 屏幕内部
        if in_round_rect(u, v, 0.170, 0.200, 0.830, 0.625, 0.025):
            color = SCREEN
            # 水平箭头轴
            if 0.275 <= u <= 0.725 and 0.400 <= v <= 0.460:
                color = ARROW
            # 右箭头头
            if 0.680 <= u <= 0.760:
                t = (u - 0.680) / 0.080
                half = 0.130 * (1 - t)
                if abs(v - 0.430) <= half:
                    color = ARROW
            # 左箭头头
            if 0.240 <= u <= 0.320:
                t = (0.320 - u) / 0.080
                half = 0.130 * (1 - t)
                if abs(v - 0.430) <= half:
                    color = ARROW
    return color


def draw(size):
    n = size * SS
    # 超采样画布
    buf = []
    for j in range(n):
        v = (j + 0.5) / n
        row = []
        for i in range(n):
            u = (i + 0.5) / n
            c = pixel_color(u, v)
            row.append((c[0], c[1], c[2], 255) if c else (0, 0, 0, 0))
        buf.append(row)

    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            acc = [0, 0, 0, 0]
            for dy in range(SS):
                for dx in range(SS):
                    c = buf[y * SS + dy][x * SS + dx]
                    acc[0] += c[0]
                    acc[1] += c[1]
                    acc[2] += c[2]
                    acc[3] += c[3]
            cnt = SS * SS
            row.extend((acc[0] // cnt, acc[1] // cnt, acc[2] // cnt, acc[3] // cnt))
        rows.append(bytes(row))
    return rows


def make_png(w, h, rows):
    def chunk(typ, data):
        return (struct.pack(">I", len(data)) + typ + data +
                struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF))
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    raw = b"".join(b"\x00" + r for r in rows)
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def make_ico(images):
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, datas = b"", b""
    for size, png in images:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset)
        datas += png
        offset += len(png)
    return header + entries + datas


def main():
    images = []
    for s in SIZES:
        rows = draw(s)
        png = make_png(s, s, rows)
        images.append((s, png))
        print("绘制 %dx%d (%d bytes)" % (s, s, len(png)))
    ico = make_ico(images)
    with open("app.ico", "wb") as f:
        f.write(ico)
    print("已生成 app.ico (%d bytes)" % len(ico))


if __name__ == "__main__":
    main()
