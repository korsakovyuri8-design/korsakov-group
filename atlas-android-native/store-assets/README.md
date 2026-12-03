# Atlas Google Play artwork

These are listing assets, not screenshots of a running app.

| Asset | Format | Purpose |
| --- | --- | --- |
| `play-icon-512.png` | 512 × 512, 32-bit RGBA PNG | Main Play listing icon |
| `feature-graphic-en.png` | 1024 × 500, 24-bit RGB PNG | English feature graphic |
| `feature-graphic-ru.png` | 1024 × 500, 24-bit RGB PNG | Russian feature graphic |
| `atlas-mark.svg` | Vector source | Atlas A / ascending arrow mark |
| `feature-graphic-*.svg` | Editable vector sources | Feature artwork |

The launcher and listing mark share the A, rising gold arrow, ink and limestone
identity of the existing Atlas icon. The new geometry is defined as vector
paths; the old 192px image was not upscaled. Adaptive foreground and monochrome
layers use the central 66 × 66dp of a 108dp canvas. The Play icon has no baked-in
rounded mask or drop shadow.

Regenerate with Inkscape 1.2+ and Noto Sans / Noto Serif installed:

```sh
python3 atlas-android/scripts/generate_assets.py
python3 atlas-android/scripts/generate_assets.py --check-only
```

These graphics contain only the product name, category and abstract route
artwork. They do not promise universal document parsing, live monitoring,
automatic booking or offline planning. Obtain actual app screenshots from the
deployed, tested build before submitting the store listing.

Requirements checked on 2026-11-23:

- https://support.google.com/googleplay/android-developer/answer/9866151
- https://developer.android.com/develop/ui/compose/system/icon_design_adaptive
