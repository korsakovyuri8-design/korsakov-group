#!/usr/bin/env python3
"""Render code-native Atlas vector artwork. Requires Inkscape 1.2+.

The A / ascending arrow and limestone / ink / gold identity follow Atlas's
existing mark. Geometry is stored here as paths, not traced from a raster or
upscaled from the previous 192px icon. The source SVGs remain editable.
"""
from __future__ import annotations

import argparse
import html
import pathlib
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'store-assets'
RES = ROOT / 'app/src/main/res'
INK = '#142C3B'
PAPER = '#FAF7F0'
GOLD = '#C99A52'
# All essential foreground geometry stays inside the central 66dp safe zone.
A = ('M54,22 L78,76 C79.5,79.5 81,81 85,82 L61,82 '
     'C66,80 67,77 64.5,71 L61,62 L40,62 L34,75 '
     'C32,79 34,81 41,82 L23,82 C28,80 30,77 33,70 Z '
     'M51,37 L42,57 L59,57 Z')
SWEEP = 'M24,76 C34,57 65,67 83,39'
ARROW = 'M77,38 L87,34 L84,45 L82,40 Z'


def write(relative: pathlib.Path, text: str) -> None:
    relative.parent.mkdir(parents=True, exist_ok=True)
    relative.write_text(text, encoding='utf-8')


def mark_svg() -> str:
    return (f'<path fill="{INK}" fill-rule="evenodd" d="{A}"/>'
            f'<path fill="none" stroke="{PAPER}" stroke-width="4.4" '
            f'stroke-linecap="round" d="{SWEEP}"/>'
            f'<path fill="none" stroke="{GOLD}" stroke-width="1.8" '
            f'stroke-linecap="round" d="{SWEEP}"/>'
            f'<path fill="{GOLD}" d="{ARROW}"/>')


def vector(monochrome: bool = False, background: bool = False) -> str:
    parts = ['<?xml version="1.0" encoding="utf-8"?>',
             '<vector xmlns:android="http://schemas.android.com/apk/res/android"',
             '    android:width="108dp" android:height="108dp"',
             '    android:viewportWidth="108" android:viewportHeight="108">']
    if background:
        parts.append(f'    <path android:fillColor="{PAPER}" android:pathData="M0,0 H108 V108 H0 Z" />')
    color = '#000000' if monochrome else INK
    parts.append(f'    <path android:fillColor="{color}" android:fillType="evenOdd" android:pathData="{A}" />')
    if not monochrome:
        parts.append(f'    <path android:fillColor="#00000000" android:strokeColor="{PAPER}" android:strokeWidth="4.4" android:strokeLineCap="round" android:pathData="{SWEEP}" />')
    sweep_color = '#000000' if monochrome else GOLD
    parts.append(f'    <path android:fillColor="#00000000" android:strokeColor="{sweep_color}" android:strokeWidth="1.8" android:strokeLineCap="round" android:pathData="{SWEEP}" />')
    parts.append(f'    <path android:fillColor="{sweep_color}" android:pathData="{ARROW}" />')
    return '\n'.join(parts + ['</vector>', ''])


def feature_svg(locale: str) -> str:
    # No phone mockup, synthetic booking, endorsement or unimplemented promise.
    label = 'TRAVEL PLANNER' if locale == 'en' else 'ПЛАНИРОВЩИК ПОЕЗДОК'
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="500" viewBox="0 0 1024 500">
  <title>Korsakov Atlas — {html.escape(label)}</title>
  <rect width="1024" height="500" fill="{PAPER}"/>
  <g fill="none" stroke="{INK}" stroke-opacity="0.07" stroke-width="1">
    <path d="M800,-120 C420,0 580,410 1140,400"/>
    <path d="M850,-130 C430,40 570,460 1160,440"/>
    <path d="M900,-140 C440,80 560,510 1180,480"/>
    <path d="M950,-150 C450,120 550,560 1200,520"/>
    <path d="M1000,-160 C460,160 540,610 1220,560"/>
  </g>
  <text x="116" y="165" font-family="Noto Sans, sans-serif" font-size="14" letter-spacing="5" fill="{INK}">KORSAKOV</text>
  <text x="110" y="283" font-family="Noto Serif, serif" font-size="118" font-style="italic" letter-spacing="-4" fill="{INK}">Atlas</text>
  <text x="116" y="339" font-family="Noto Sans, sans-serif" font-size="{17 if locale == 'ru' else 18}" letter-spacing="{2 if locale == 'ru' else 3}" fill="{INK}">{label}</text>
  <path d="M620,322 C665,276 708,306 756,264 C790,234 807,202 854,174" fill="none" stroke="{GOLD}" stroke-width="3"/>
  <g fill="{PAPER}" stroke="{INK}" stroke-width="2.5">
    <circle cx="620" cy="322" r="8"/>
    <circle cx="756" cy="264" r="8"/>
  </g>
  <path d="M842,173 L865,167 L854,190 L852,178 Z" fill="{GOLD}"/>
</svg>
'''


def verify_png(path: pathlib.Path, width: int, height: int, color_type: int) -> None:
    raw = path.read_bytes()
    if raw[:8] != b'\x89PNG\r\n\x1a\n' or raw[12:16] != b'IHDR':
        raise SystemExit('Invalid PNG: ' + path.name)
    w, h, depth, mode = struct.unpack('>IIBB', raw[16:26])
    if (w, h, depth, mode) != (width, height, 8, color_type):
        raise SystemExit('Unexpected PNG dimensions / mode: ' + path.name)
    if path.name == 'play-icon-512.png' and len(raw) > 1024 * 1024:
        raise SystemExit('Play icon exceeds 1024KB')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inkscape', default='inkscape')
    parser.add_argument('--check-only', action='store_true')
    args = parser.parse_args()
    if args.check_only:
        verify_png(ASSETS / 'play-icon-512.png', 512, 512, 6)
        for locale in ('en', 'ru'):
            verify_png(ASSETS / f'feature-graphic-{locale}.png', 1024, 500, 2)
        for file in RES.rglob('*.xml'):
            ET.parse(file)
        print('Store PNG dimensions, color modes, icon size and XML are valid')
        return
    if not shutil.which(args.inkscape):
        raise SystemExit('Install Inkscape 1.2+ to regenerate the checked-in graphics')
    write(ASSETS / 'atlas-mark.svg', f'<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 108 108"><title>Atlas</title><rect width="108" height="108" fill="{PAPER}"/>{mark_svg()}</svg>\n')
    write(RES / 'drawable/atlas_foreground.xml', vector())
    write(RES / 'drawable/atlas_monochrome.xml', vector(monochrome=True))
    write(RES / 'mipmap-anydpi/ic_launcher.xml', vector(background=True))
    for locale in ('en', 'ru'):
        write(ASSETS / f'feature-graphic-{locale}.svg', feature_svg(locale))
    items = [('atlas-mark.svg', 'play-icon-512.png', 'RGBA_8')]
    items.extend((f'feature-graphic-{locale}.svg', f'feature-graphic-{locale}.png', 'RGB_8') for locale in ('en', 'ru'))
    for source, target, mode in items:
        subprocess.run([args.inkscape, str(ASSETS / source), '--export-area-page',
                        '--export-png-color-mode=' + mode,
                        '--export-filename=' + str(ASSETS / target)], check=True)
    verify_png(ASSETS / 'play-icon-512.png', 512, 512, 6)
    for locale in ('en', 'ru'):
        verify_png(ASSETS / f'feature-graphic-{locale}.png', 1024, 500, 2)
    print('Generated Atlas SVG, vector launcher layers and Google Play PNG assets')


if __name__ == '__main__':
    main()
