# The short plan

One file, `short.json`: which lines stay, which words are shown when, which clips. `make-plan` adds the rest (places, sizes, cuts between two sizes of him, face, logo row, last card, checks) and writes `edit-plan.json`. **All seconds are seconds of the recording**, copied from `lines.txt`, never seconds of the finished video. Paths may start with `~` or be relative to the file.

```json
{
  "name": "tasting-ad",
  "recording": "raw-speaker.mov",
  "logo": ["logo-light.svg", "logo-dark.svg"],
  "lines": [
    {"from": 8.95, "to": 12.40, "show": "Your@9.02 coffee@9.30 / tastes@9.80 <bitter?>@10.31"},
    {"from": 25.41, "to": 30.70, "cut_at": [28.10],
     "show": [{"list": "Beans@26.28 Water@27.43 Milk@28.04", "show": "all@28.86 ==old==@29.27"}]},
    {"from": 84.63, "to": 89.95, "show": ["We@84.72 roast@84.91 / ==every==@85.24 ==day==@85.61", "and@87.20 {deliver}@87.63"]},
    {"from": 191.09, "to": 198.60, "show": "Come@191.16 on@191.42 / ==Friday==@191.82"}
  ],
  "scenes": [{"clip": "door.mov", "clip_from": 2.0, "from": 194.4, "to": 198.6}],
  "row": [{"text": "Coffee, Northside"}, {"text": "Free tasting, Northside", "from": 84.63}],
  "card": {"title": "Free tasting", "sub": "Northside Roasters, Friday at 9", "url": "Book a table", "tagline": "Good coffee ==every morning=="}
}
```

**lines**, in the order of the video
- `from`, `to`: the safe edges of the stretch in `lines.txt`. Quiet is trimmed to a natural beat for you, so take the edges as they stand. To begin or end inside a stretch, cut in a gap between two words, about 0.05 s from each.
- `show`: one page of words or a list of pages. A page stands until the next one begins. Two lines at most, about 2 to 6 words. Show the words that carry the sentence, not all of them. A page on one line stands larger.
- **The very first picture is the cover**: give all words of the first page the line's `from`, so that the hook stands there complete at 0.0. This is the one exception to "each word on the second he says it".
- **Points that stay**: where he names two or three short things one after the other, let them collect as a `list` instead of one page each, with the sentence under it. Where he later says what solves them, show the same list again with `ticks`. People remember these more than running words.
- `word@second`; `/` begins the second line; `==key==` the accent colour, `<red>` for the trouble, `{green}` for the good; `_` for a space inside one word.
- `cut_at`: seconds inside the line where the size of him changes, at a change of thought. Between lines it changes by itself. `size`: `wide` or `close` if you want to choose; where his chin hangs low he stays close.
- `runs_on: true`: the next line goes on in the same sentence (a slip was taken out). `beat_ms`: a longer pause you want.

**A page as an object**: `show` as above, and if needed
- `list`: up to three short things side by side, `show` is then the sentence under them. `ticks`: one second for every thing in the list. `note`: a small line under the words.
- `box`: another place, `[left, top, right, bottom]`. In a scene where a face is large and low, put the page at the top: `[65, 300, 1015, 560]`. A scene and its page should begin with the same word.
- `swap`: his hand knocks the last word away and another drops in: `{"to": "CLOSED", "tone": "bad", "hit_t": 11.20, "land_t": 11.40, "push": [760, -30]}`. `push` is right and down in pixels, `hit_t` the moment his hand passes. `tone`: `bad` is red, `good` green. If the job card names a swap, it must be in the video. The two words may carry the meaning and need not be words he says. If his hand does not pass there, say so in your answer; do not leave it out silently.
  In a job card it reads like this, with both words and both seconds: "Opening: `Your shop / OPEN`. His hand knocks OPEN away at 11.20 s of the recording, CLOSED in red lands at 11.40 s."

**scenes**: `clip`, `clip_from` (second in the clip), `from`, `to` (seconds of the recording, he keeps talking under it). If needed `speed` (a clip with 30 pictures a second is not slowed down, it judders), `focus_x`, `focus_y`, `zoom`, `blur_regions`, `hide_row: true`, `face: [left, top, right, bottom]`.

**row**: the quiet line beside the logo. `from`, `to` if it changes. The logo itself stays in every scene. If only the text on the right would stand on a face, let the text pause there: one part ends (`to`) where the scene begins, the next begins (`from`) where it ends. `hide_row: true` in a scene takes the logo away too, so use it only if a face is under the logo itself and no other stretch of the clip helps. **card**: the last card, 4.7 s, so that it stands complete for 4; `card_s` changes that, never below 4.

**still_screen**: `{"empty_at": 27.5, "text": [700, 560, 1060, 700]}` takes the text off a screen behind him. `empty_at` is a second in which he does not stand in front of it, `text` the place of all its text (left, top, right, bottom) on a frame of the recording scaled to 1080x1920. It costs about two minutes at the first preview, so only if something private or of another offer can be read there.

**language**: what the check of the finished video listens for. Without it `hi` (Hindi); for a video in English write `"language": "en"`.

**more**: anything of the full plan, laid over the result, for example `{"qa": {"language": "en"}}`. See REFERENCE.md.
