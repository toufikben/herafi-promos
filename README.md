# Herafi DZ — promo films

Six vertical (1080×1920, 24 fps) story-style ads for **حرفي الجزائر**
(Herafi DZ), drawn and rendered entirely in code — no stock footage, no
video model.

| film | style | story |
|---|---|---|
| `herafi-leak-night` | midnight rain | A leak at night: find a plumber in your wilaya |
| `herafi-join-shop` | blueprint | Craftsmen: register free, your shop appears in the directory |
| `herafi-ratings` | comic halftone | Real verified ratings build trust |
| `herafi-boost` | spotlight stage | One-tap ad request: wilaya or national boost, operator-approved |
| `herafi-call-direct` | keynote minimal | Call or WhatsApp the craftsman directly, no middlemen |
| `herafi-69-wilayas` | map network | Search across all 69 wilayas by name, trade or place |

## Render

GitHub Actions → **Render Herafi promos** → Run workflow. The
`herafi-promos` artifact carries the mp4s plus one QC still per scene
(`qc_<film>_s<n>.png`).

Locally (needs an Arabic Noto font under `/usr/share/fonts`):

```sh
pip install pillow arabic-reshaper python-bidi
python render.py            # all films
python render.py herafi-boost   # just one
```

Frames are drawn with Pillow (Arabic shaped via arabic-reshaper +
python-bidi), encoded with ffmpeg (libx264, yuv420p, faststart).
