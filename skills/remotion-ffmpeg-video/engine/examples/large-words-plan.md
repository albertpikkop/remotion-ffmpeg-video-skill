# Sample plan: an ad with large words

A made-up coffee shop. This plan shows the parts that `sample-reel-plan.json` does not have:

- `headline_panel`: large words straight on the picture instead of captions. `face_box` is his face in pixels of the footage, and no word may touch it. A scene without a face says `"faceBox": "none"`.
- `still_screen`: takes the text off a screen behind him. At `empty_at` nobody stands in front of that screen. Needs a phone on a stand and OpenCV.
- `end_cta` with `"style": "dark"`: a last card in one plain colour.
- `"placement": "ad"`: every word stays between y 285 and y 1248, where Meta neither crops nor covers it.

```json
{
  "name": "sample-tasting-ad",
  "title": "Northside Roasters: Free Tasting",
  "placement": "ad",
  "source": {"path": "raw-speaker.mov", "pause_tightening": {"enabled": true}},
  "pieces": [
    {"id": "hook", "start": 1.2, "end": 5.2},
    {"id": "list", "start": 9.0, "end": 15.0},
    {"id": "offer", "start": 21.4, "end": 25.4}
  ],
  "end_hold_s": 4.4,
  "still_screen": {"enabled": true, "empty_at": 27.5, "text": [700, 560, 1060, 700]},
  "broll": [{"id": "pour", "path": "broll-1.mp4", "speed": 0.8, "start_s": 1.0}],
  "shots": [
    {"t0": 0.0, "t1": 4.0, "kind": "talking", "scaleFrom": 1.0, "scaleTo": 1.04},
    {"t0": 4.0, "t1": 10.0, "kind": "broll_full", "clip": "pour", "zoomFrom": 1.0, "zoomTo": 1.05, "faceBox": "none"},
    {"t0": 10.0, "t1": 14.0, "kind": "talking", "scaleFrom": 1.04, "scaleTo": 1.0},
    {"t0": 14.0, "t1": 18.4, "kind": "end_hold", "scaleFrom": 1.0, "scaleTo": 1.03}
  ],
  "headline_panel": {
    "enabled": true,
    "face_box": [330, 470, 750, 960],
    "logo": {"path": "logo-for-dark.png", "dark_path": "logo-for-light.png", "box": [65, 310, 280, 80]},
    "tag": {"text": "Free on ==Friday==", "size": 38, "y": 365},
    "pages": [
      {"kind": "phrase", "t0": 0.0, "t1": 4.0, "box": [65, 1050, 1015, 1240],
       "words": [{"t": 0.2, "text": "Your"}, {"t": 0.5, "text": "coffee"}, {"t": 1.1, "text": "tastes"}, {"t": 1.6, "text": "bitter?", "tone": "bad"}]},
      {"kind": "stack", "t0": 4.0, "t1": 10.0, "box": [65, 440, 1015, 900],
       "items": [{"t": 4.3, "text": "Fresh beans", "tick_t": 5.4}, {"t": 6.0, "text": "Clean water", "tick_t": 7.1}, {"t": 7.6, "text": "Slow pour", "tick_t": 8.8}]},
      {"kind": "phrase", "t0": 10.0, "t1": 14.0, "box": [65, 1050, 1015, 1240],
       "words": [{"t": 10.2, "text": "Come"}, {"t": 10.5, "text": "and"}, {"t": 10.8, "text": "taste", "key": true}, {"t": 11.2, "text": "it"}]}
    ]
  },
  "end_cta": {
    "mode": "end_card", "style": "dark", "start_s": 14.4,
    "logo_path": "logo-for-dark.png", "tagline": "Good coffee\n==every morning==",
    "title": "Free tasting", "sub": "Northside Roasters, Friday at 9", "url": "Book a table",
    "bg_color": "#0E1014", "text_color": "#FAF1E4", "accent_color": "#E78B2F"
  },
  "qa": {
    "language": "en",
    "safe_area": {"enabled": true, "top_px": 285, "bottom_px": 672, "left_px": 65, "right_px": 65}
  }
}
```
