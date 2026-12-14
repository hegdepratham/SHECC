#!/usr/bin/env python3
"""
generate_pieces.py - Render crisp anti-aliased Staunton piece PNGs with drop shadows
using python-chess SVG paths and Pillow supersampling.
"""

import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import chess.svg
from PIL import Image, ImageDraw, ImageFilter

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets" / "pieces"

# Chess.com Neo-inspired palette remapping
WHITE_FILL = (249, 249, 246, 255)
WHITE_STROKE = (52, 49, 46, 255)
BLACK_FILL = (62, 60, 57, 255)
BLACK_STROKE = (35, 33, 31, 255)
BLACK_DETAIL = (218, 216, 210, 255)

TOKEN_RE = re.compile(r"[A-Za-z]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?")


def map_color(raw: str | None, is_black_piece: bool, is_stroke: bool) -> tuple[int, int, int, int] | None:
    if raw is None or raw == "none":
        return None
    r = raw.strip().lower()
    if r in ("#fff", "#ffffff", "white"):
        if is_black_piece:
            return BLACK_DETAIL
        return WHITE_FILL
    if r in ("#000", "#000000", "black"):
        if not is_black_piece:
            return WHITE_STROKE
        return BLACK_STROKE if is_stroke else BLACK_FILL
    if r in ("#ececec",):
        return BLACK_DETAIL if is_black_piece else WHITE_STROKE
    return BLACK_STROKE if is_stroke else BLACK_FILL


def parse_style(elem: ET.Element) -> dict[str, str]:
    props = {}
    for k in ("fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "transform"):
        if k in elem.attrib:
            props[k] = elem.attrib[k]
    style = elem.attrib.get("style", "")
    for part in style.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            props[k.strip()] = v.strip()
    return props


def parse_transform(tr: str | None) -> tuple[float, float, float, float, float, float]:
    if not tr:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    m = re.match(r"matrix\(([^)]+)\)", tr.strip())
    if m:
        nums = [float(x) for x in re.split(r"[\s,]+", m.group(1).strip()) if x]
        if len(nums) == 6:
            return tuple(nums)  # type: ignore
    return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def apply_mat(pt: tuple[float, float], mat: tuple[float, float, float, float, float, float]) -> tuple[float, float]:
    a, b, c, d, e, f = mat
    x, y = pt
    return (a * x + c * y + e, b * x + d * y + f)


def svg_arc_points(
    p0: tuple[float, float],
    rx: float,
    ry: float,
    phi_deg: float,
    large_arc: int,
    sweep: int,
    p1: tuple[float, float],
    steps: int = 24,
) -> list[tuple[float, float]]:
    x1, y1 = p0
    x2, y2 = p1
    if (x1 == x2 and y1 == y2) or rx == 0 or ry == 0:
        return [p1]
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(phi_deg % 360.0)
    cos_phi, sin_phi = math.cos(phi), math.sin(phi)

    dx2 = (x1 - x2) / 2.0
    dy2 = (y1 - y2) / 2.0
    x1p = cos_phi * dx2 + sin_phi * dy2
    y1p = -sin_phi * dx2 + cos_phi * dy2

    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1.0:
        s = math.sqrt(lam)
        rx *= s
        ry *= s

    rx2, ry2 = rx * rx, ry * ry
    x1p2, y1p2 = x1p * x1p, y1p * y1p
    num = max(0.0, rx2 * ry2 - rx2 * y1p2 - ry2 * x1p2)
    den = rx2 * y1p2 + ry2 * x1p2
    coef = math.sqrt(num / den) if den > 1e-12 else 0.0
    if large_arc == sweep:
        coef = -coef

    cxp = coef * ((rx * y1p) / ry)
    cyp = coef * (-(ry * x1p) / rx)

    cx = cos_phi * cxp - sin_phi * cyp + (x1 + x2) / 2.0
    cy = sin_phi * cxp + cos_phi * cyp + (y1 + y2) / 2.0

    def vec_angle(ux: float, uy: float, vx: float, vy: float) -> float:
        dot = ux * vx + uy * vy
        n = math.sqrt((ux * ux + uy * uy) * (vx * vx + vy * vy))
        val = max(-1.0, min(1.0, dot / n)) if n > 1e-12 else 1.0
        ang = math.acos(val)
        if ux * vy - uy * vx < 0:
            ang = -ang
        return ang

    ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
    vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
    theta1 = vec_angle(1.0, 0.0, ux, uy)
    dtheta = vec_angle(ux, uy, vx, vy)
    if sweep == 0 and dtheta > 0:
        dtheta -= 2.0 * math.pi
    elif sweep == 1 and dtheta < 0:
        dtheta += 2.0 * math.pi

    pts: list[tuple[float, float]] = []
    for i in range(1, steps + 1):
        t = theta1 + dtheta * (i / steps)
        px = rx * math.cos(t)
        py = ry * math.sin(t)
        pts.append((cos_phi * px - sin_phi * py + cx, sin_phi * px + cos_phi * py + cy))
    return pts


def sample_svg_path(d: str) -> list[tuple[list[tuple[float, float]], bool]]:
    tokens = TOKEN_RE.findall(d)
    idx = 0
    subpaths: list[tuple[list[tuple[float, float]], bool]] = []
    cur_pts: list[tuple[float, float]] = []
    cx, cy = 0.0, 0.0
    sx, sy = 0.0, 0.0
    last_ctrl: tuple[float, float] | None = None
    last_cmd = ""
    cmd = ""

    def is_num(tok: str) -> bool:
        return not (len(tok) == 1 and tok.isalpha())

    def next_f() -> float:
        nonlocal idx
        v = float(tokens[idx])
        idx += 1
        return v

    while idx < len(tokens):
        if not is_num(tokens[idx]):
            cmd = tokens[idx]
            idx += 1
        elif cmd == "":
            break

        if cmd in ("M", "m"):
            if cur_pts:
                subpaths.append((cur_pts, False))
                cur_pts = []
            x, y = next_f(), next_f()
            if cmd == "m":
                x += cx
                y += cy
            cx, cy = x, y
            sx, sy = x, y
            cur_pts = [(cx, cy)]
            cmd = "L" if cmd == "M" else "l"
            last_ctrl = None

        elif cmd in ("L", "l"):
            x, y = next_f(), next_f()
            if cmd == "l":
                x += cx
                y += cy
            cx, cy = x, y
            cur_pts.append((cx, cy))
            last_ctrl = None

        elif cmd in ("H", "h"):
            x = next_f()
            if cmd == "h":
                x += cx
            cx = x
            cur_pts.append((cx, cy))
            last_ctrl = None

        elif cmd in ("V", "v"):
            y = next_f()
            if cmd == "v":
                y += cy
            cy = y
            cur_pts.append((cx, cy))
            last_ctrl = None

        elif cmd in ("C", "c"):
            x1, y1, x2, y2, x, y = next_f(), next_f(), next_f(), next_f(), next_f(), next_f()
            if cmd == "c":
                x1 += cx; y1 += cy
                x2 += cx; y2 += cy
                x += cx; y += cy
            p0 = (cx, cy)
            steps = 20
            for i in range(1, steps + 1):
                t = i / steps
                mt = 1.0 - t
                px = mt**3 * p0[0] + 3 * mt**2 * t * x1 + 3 * mt * t**2 * x2 + t**3 * x
                py = mt**3 * p0[1] + 3 * mt**2 * t * y1 + 3 * mt * t**2 * y2 + t**3 * y
                cur_pts.append((px, py))
            last_ctrl = (x2, y2)
            cx, cy = x, y

        elif cmd in ("S", "s"):
            if last_cmd in ("C", "c", "S", "s") and last_ctrl is not None:
                x1 = 2 * cx - last_ctrl[0]
                y1 = 2 * cy - last_ctrl[1]
            else:
                x1, y1 = cx, cy
            x2, y2, x, y = next_f(), next_f(), next_f(), next_f()
            if cmd == "s":
                x2 += cx; y2 += cy
                x += cx; y += cy
            p0 = (cx, cy)
            steps = 20
            for i in range(1, steps + 1):
                t = i / steps
                mt = 1.0 - t
                px = mt**3 * p0[0] + 3 * mt**2 * t * x1 + 3 * mt * t**2 * x2 + t**3 * x
                py = mt**3 * p0[1] + 3 * mt**2 * t * y1 + 3 * mt * t**2 * y2 + t**3 * y
                cur_pts.append((px, py))
            last_ctrl = (x2, y2)
            cx, cy = x, y

        elif cmd in ("A", "a"):
            rx, ry, rot = next_f(), next_f(), next_f()
            large_arc, sweep = int(next_f()), int(next_f())
            x, y = next_f(), next_f()
            if cmd == "a":
                x += cx
                y += cy
            arc_pts = svg_arc_points((cx, cy), rx, ry, rot, large_arc, sweep, (x, y))
            cur_pts.extend(arc_pts)
            cx, cy = x, y
            last_ctrl = None

        elif cmd in ("Z", "z"):
            if cur_pts:
                subpaths.append((cur_pts, True))
                cur_pts = []
            cx, cy = sx, sy
            last_ctrl = None
            cmd = ""

        last_cmd = cmd

    if cur_pts:
        subpaths.append((cur_pts, False))
    return subpaths


def draw_stroke_polyline(draw: ImageDraw.ImageDraw, pts: list[tuple[float, float]], closed: bool, color: tuple[int, int, int, int], width: float) -> None:
    if len(pts) < 2:
        return
    full = pts + ([pts[0]] if closed else [])
    w_int = max(1, int(round(width)))
    draw.line(full, fill=color, width=w_int, joint="curve")
    r = w_int / 2.0
    for px, py in full:
        draw.ellipse((px - r, py - r, px + r, py + r), fill=color)


def render_piece_png(symbol: str, out_size: int = 160) -> Image.Image:
    ss = 6  # 6x supersampling (45 * 14 = 630px canvas -> downsampled cleanly)
    scale = (out_size / 45.0) * ss
    dim = int(round(45.0 * scale))
    canvas = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    is_black = symbol.islower()
    root = ET.fromstring(chess.svg.PIECES[symbol])

    def walk(elem: ET.Element, inherited: dict[str, str]) -> None:
        props = dict(inherited)
        props.update(parse_style(elem))
        tag = elem.tag.split("}")[-1]

        if tag == "g":
            for child in elem:
                walk(child, props)
            return

        fill_col = map_color(props.get("fill"), is_black, False)
        stroke_col = map_color(props.get("stroke"), is_black, True)
        sw = float(props.get("stroke-width", "1.5")) * scale
        mat = parse_transform(props.get("transform"))

        if tag == "circle":
            cx = float(elem.attrib["cx"])
            cy = float(elem.attrib["cy"])
            r = float(elem.attrib["r"])
            pts = [
                apply_mat((cx + r * math.cos(2 * math.pi * i / 36), cy + r * math.sin(2 * math.pi * i / 36)), mat)
                for i in range(36)
            ]
            spts = [(x * scale, y * scale) for x, y in pts]
            if fill_col:
                draw.polygon(spts, fill=fill_col)
            if stroke_col and sw > 0:
                draw_stroke_polyline(draw, spts, True, stroke_col, sw)

        elif tag == "path":
            subpaths = sample_svg_path(elem.attrib["d"])
            for pts, closed in subpaths:
                tpts = [apply_mat(p, mat) for p in pts]
                spts = [(x * scale, y * scale) for x, y in tpts]
                if fill_col and len(spts) >= 3:
                    draw.polygon(spts, fill=fill_col)
                if stroke_col and sw > 0:
                    draw_stroke_polyline(draw, spts, closed, stroke_col, sw)

    walk(root, {})

    # Downsample crisp RGBA piece
    piece_img = canvas.resize((out_size, out_size), Image.Resampling.LANCZOS)

    # Add subtle Chess.com-style drop shadow underneath
    alpha = piece_img.getchannel("A")
    shadow_alpha = alpha.point(lambda a: int(a * 0.28))
    shadow = Image.new("RGBA", (out_size, out_size), (0, 0, 0, 0))
    shadow.paste((0, 0, 0, 255), (0, int(out_size * 0.03)), shadow_alpha)
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=max(1.0, out_size * 0.018)))

    final = Image.alpha_composite(shadow, piece_img)
    return final


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    name_map = {
        "P": "wP", "N": "wN", "B": "wB", "R": "wR", "Q": "wQ", "K": "wK",
        "p": "bP", "n": "bN", "b": "bB", "r": "bR", "q": "bQ", "k": "bK",
    }
    for sym, fname in name_map.items():
        img = render_piece_png(sym, out_size=180)
        out = ASSETS_DIR / f"{fname}.png"
        img.save(out, "PNG")
        print(f"Generated {out.name} ({img.size[0]}x{img.size[1]})")


if __name__ == "__main__":
    main()
