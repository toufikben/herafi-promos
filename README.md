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

Batch 2 — longer animated stories (hook prop animation, phone bobbing,
staggered benefit cards, animated screens):

| film | style / motion | story |
|---|---|---|
| `herafi-sparks` | night + flickering sparks | Power fault at night, electrician to the rescue |
| `herafi-barber-day` | keynote + sun arc | Your day starts with a haircut near you |
| `herafi-renovation` | blueprint + before/after wipe | A room gets a new life, wipe-revealed |
| `herafi-moving-van` | map + driving van | Moving day without chaos |
| `herafi-review-stars` | stage + sequential star fill | Your review helps the next customer |
| `herafi-wedding-countdown` | comic + 3-2-1 countdown | Wedding makeup artist, booked in time |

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
