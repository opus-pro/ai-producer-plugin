# Aesthetic rules

These rules hold over every fine cut, with a reference or without one. They decide what the edit shows, how much of it, and whether it reads, and they set a few numeric floors. How things move and cut - effects, curves, speeds, transitions, cutting techniques, palette, type and the caption look - comes from the reference, as the [reference style skill](../../aip-reference-style/SKILL.md) says, and without a reference from the [creative direction](../SKILL.md#creative-direction). Where a reference or the creative direction sets a number past a floor here, take the floor and keep everything else.

When rules disagree, decide in this order:

1. Every word whole and readable (section 3.2). Nothing outranks it, the user's words included.
2. The user's own words.
3. The rest of these rules.
4. The reference; without one, the creative direction.
5. Your own judgment.

## Terms

- **Speaker shot**: the speaker is the subject of the frame, with or without an overlay on it.
- **Overlay**: text, a graphic or a picture on a speaker shot; the speaker stays full size and live.
- **Showcase shot**: the subject is not the speaker: full screen (B-roll, a full-screen graphic, a 3D scene, full-screen text) or a seat that keeps the speaker small beside the payload.
- **Beat**: a change of picture the viewer clearly notices: a new showcase shot or overlay, a layout change, or a camera treatment such as a punch-in or a monochrome aside. Small motion inside one picture is not a beat.
- **Jump cut**: a cut where the rough cut joins two pieces of one continuous shot.
- **Real thing** and **concept**: see section 1.

## 1. Material: real things as real imagery, concepts as animation

For each line that takes a graphic (section 2), first decide what it means within the whole video's topic, then sort that meaning, never the words, into a real thing or a concept below. A place, group or object named only in passing is not the subject: show what the speaker says about it. An idiom or metaphor is read as its meaning, never as the picture in its words, even when the speaker builds on that picture: in a budgeting video, "the floodgates opened" is the spending line jumping, not water. A word said in passing is never a stock shot of itself: "the market" in a talk about pricing is the prices the speaker means, not a trading floor. Before using a picture, ask whether it would fit the same word in a video on any other topic: if it would, it shows the word, not this video, so show what this video says about it, or keep the speaker.

**Real things** exist and can be filmed or captured: a logo, a product, a person, a place, a news event, a software interface.

- Use the real material the [research](supporting-visuals.md) found, B-roll or images. Present it the way the reference presents material of the same kind: its container, frame and entrance. Where the reference shows no such example, show the material cleanly as it is, with no source label, license notice (such as CC BY), or credit overlay. Add a short outlet or date caption only when the speaker explicitly cites a news report, study, or dated event where the source itself is the point. Authored graphics and logos carry no source label.
- Keep material undistorted and sharp: hold its aspect ratio, and never show it larger than 1.5x its own pixel size. Leave out material that carries a watermark, someone else's captions, or another platform's player or feed around it; an interface the speaker talks about is the subject, not that frame.
- Material whose orientation differs from the canvas never sits on black bars: place it in the reference's container for that kind of material, or crop it to its subject.
- An interface screenshot or screen recording pushes in on the part the speaker is talking about, until the interface's text reaches body size (section 3.2).
- The user's own footage shows the speaker only live, in sync with the words: the speaker clip at any framing, seated, cut out, or inside a frame, border or shape. A still taken from it is never material: it never fills a photo, thumbnail, tile, card or any other image slot. The speaker from another moment of the recording never plays over the voice either, talking or silent: a pause where the speaker sits still reads as a frozen picture under the words. Footage in the recording that shows something other than the speaker, such as a product or a place, is material like any B-roll.
- When the speaker holds, uses or points at the thing they name, that shot is its material: keep it, push in or label it at most, and fetch nothing.
- A slot no real material fills becomes a seat where section 2 allows one, the live speaker clip in that frame as the [framing skill](../../aip-framing/SKILL.md) builds one, or the beat takes a layout without the slot.

Why: viewers believe what they can see, so real material is the argument. A stretched, blurred or watermarked one argues against the speaker, and a still of the speaker passed off as a photo reads as padding.

**Concepts** are mechanisms, scale, data, processes, logical breakdowns, causes, and anything else the speaker cannot point at. Animate them. Make the animation accurate, obvious and lean first, then choose 2D or 3D:

- **Accurate**: the relationships drawn (size, ratio, order, direction of cause) match what the speaker says, in the video's own subject, never a stock metaphor such as gears for a mind. "Tripled" means the new bar is three times the height of the old one.
- **Obvious**: a viewer reads what the picture says at a glance, without narration.
- **Lean**: the fewest elements that make the idea clear. Show a quantity with one strong element: a big number, a counter running up, a stack of cards with visible thickness, a long bar. Once repeated elements are too many to count at a glance, about ten, switch to one of these. "A hundred takes" is a thick stack of cards and a counter running to 100, not a hundred avatars.
- **Once**: say each piece of information one way. When the caption already says "over seven hundred people", the picture shows that scale one way, a big number or an abstract figure, never both.
- **2D or 3D, whichever is more accurate and more obvious**:
  - 2D motion graphics suit flat structure: steps, comparisons, charts, chains of argument. Use 2D whenever the viewer compares values, because perspective distorts lengths and areas.
  - 3D suits content that is spatial by nature: scale, hierarchy, internal structure, spatial relationships. Build a Three.js scene under the [composition contract](../../aip-composition/SKILL.md)'s code-drawn rules, or give DOM elements real depth with CSS 3D (`perspective`, `translateZ`, `rotateX/Y`).
- In 2D or 3D, text faces the camera.
- **Finished, not stock**: never a lone icon or shape on an empty ground, clip-art people, blobs or a placeholder interface: a mock window, card or bar holding only a play button, a file name, a person icon or blank lines.

Why: a concept has no footage to film, so the animation exists to make the viewer understand it.

When a sentence names both a real thing and a concept, show the one that carries the sentence's new information: the word the caption would emphasize, usually the object or the number, not the subject already on screen.

### 1.1 B-roll and photos

Pictures that are not the speaker, on every edit, a later request included:

- **One look.** Name the edit's look in one line (filmed or drawn, colour, polish, brand, a reference's footage treatment); a picture that breaks it is left out or graded to match. The thumbnails you picked from are the look check: open no pick one by one and grid no fetched clip; look at the picks together once more only if truly needed, and check the fit once more on the final frames.
- **The real thing or nothing.** A named person, group, product, place or event is shown only by itself, never its picture by a look-alike; else keep the speaker or show type. Order: the user's uploads; what the speaker shows on camera (fetch nothing); official material; Commons photos of the real thing; stock for generic things only, searched in English.
- **The key point.** Picture only the thing a line is about, the word the captions emphasize.
- **The plan row.** One short plan line per picture: meaning -> thing -> source, after section 1's other-topic check (run, not written). A row that cannot name all three keeps the speaker.

| The line shows | Place it as |
| --- | --- |
| One thing to recognize | A card over the speaker |
| An action or a place | Footage, 2 to 3 s, as a card or split over the speaker; full screen only when the action itself needs the whole frame and the clip is sharp at canvas size |
| Library (stock) footage | A card unless full screen is earned as above |
| A before and after | A split |
| Anything not sharp enough to fill the frame | A card only |

A reference's B-roll treatment and share come first, and its share is a ceiling, never a target. Without one, B-roll stays under half the runtime, the speaker opens and closes the edit for at least 1.5 s each, a card leaves by the end of its sentence, and no card or split covers the face or the captions. A request for more pictures sets how many and what kind, never what a line means; "no B-roll", "only my clips" and "no stock" hold for the whole edit.

Why: a wrong picture costs more than none.

## 2. Rhythm: the speaker first

- Keep the rhythm the reference or the creative direction sets, but no two neighboring beats are more than 6 s apart.
- Only the few lines the viewer must see take a graphic: a key number, a list, a step, a product or a contrast. A reference sets how many.
- Overlays carry the graphics; punch-ins and reframes carry the pace between them.
- Full screen is earned by the picture, never a share to fill. Without a reference, it is a regular beat, a few times a minute and a few seconds each, for the picture that most needs the frame, such as a screen the words point at, while library footage stays a card; most other pictures become overlays, and the speaker stays on screen for most of the video. With a reference, its own share and rhythm as a ceiling, never a target: at most about as many cut-aways a minute, each about as long, and none where it shows none. User-supplied footage is outside both limits: full frame wherever its action needs.
- A seat appears only where a reference shows one; without a reference, one may hold a picture the speaker talks over, such as a screen or chart, never by default. A cutout appears only where a reference shows one, framing footage or a graphic, never text alone.
- When there is a lot to show, split it into separate moments of 2 to 4 s with the speaker between, unless the reference runs them back to back; no single picture holds for 10 s.
- Two neighboring showcase shots never look the same: change the layout, the arrangement or the kind of material.

Why: without a reference, creators stay on screen and cut away briefly to what the words point at.

### 2.1 Opening and ending

- The first frame is the cover: feeds and some platforms show it as the thumbnail. It shows the speaker or real content, never a blank or single-color plate, and the first beat lands within the first sentence.
- The edit ends within 0.5 s of the last word, unless the user supplies or asks for a closing picture (a logo, an end card, an outro, as a video, an image or a card): that plays whole after the last word, as the composition skill places it. Its last frame is a settled picture, never an element halfway through its entrance and never an empty plate.

Why: a blank first frame is a blank cover, and a tail after the last word is dead air the viewer scrolls past, unless it shows the closing picture the user asked for.

### 2.2 Picture follows speech

- An element arrives with the word that names it: at most 0.3 s before that word starts, never after it. A list fills item by item as the speaker names each one.
- A card, ground or slot never shows empty: it arrives with its first content.
- Keep each new element hidden until its word. At both ends of a full-screen graphic, keep the speaker or outgoing picture visible until the next picture is readable.
- A beat boundary falls between words, at a phrase or sentence boundary where there is one, never inside a word.
- When the speaker moves on to the next topic, the previous topic's picture leaves at that sentence boundary.

Why: a picture that runs ahead spoils the line, and one that lags behind reads as a mistake.

### 2.3 Jump cuts

At every jump cut, the framing on the two sides differs - full frame against 1.25x or more on the face, or a recomposition toward one side - unless a showcase shot covers it. Each reframe is a zoom effect host with no ramp in or out, and no two framings in a row match.

Why: with the same framing on both sides, the speaker's head jumps and the edit reads as broken; a change of framing reads as deliberate.

## 3. Layout and text: one thing per screen

### 3.1 When it does not fit, cut content, not size

When a layout cannot hold its content, try in order:

1. Remove secondary elements and keep only the one that supports this sentence.
2. Split it across several beats.
3. Simplify the graphic itself: fewer nodes, shorter text.

Layout scale and type size stay as they are.

### 3.2 Text whole and readable

- **Whole**: every character stays inside the safe area from its entrance to its exit, including the largest moment of any scale, bounce or emphasis. The safe area keeps clear, as a share of the canvas:

  | Canvas | Left | Right | Top | Bottom |
  | --- | --- | --- | --- | --- |
  | Portrait | 8% of the width | 12% of the width, for the platform's buttons | 10% of the height | 20% of the height, for the platform's caption bar |
  | Landscape or square | 8% of the width | 8% of the width | 8% of the height | 8% of the height |

- **Size by tier**: body text is at least 4% of the canvas's short side (44 px on a 1080-wide canvas), and a headline is a tier larger. The tier sets the size, and once set it never shrinks for one line.
- **Let layout break the lines**: set the text box's `max-width` to the safe area's width and let the text wrap. A manual break (`<br>`, or `white-space: nowrap` on each line) guesses how many characters fit without knowing the face's real widths, and it is the usual cause of overflow. Keep a reference's own breaks.
- **When it does not fit**, in order: break the lines differently (an emphasized word alone on its line works best), cut words, move the rest to the next beat. Text the user gives word for word is never cut: it only breaks differently, a long token such as a link or a product name wrapping anywhere (`overflow-wrap: anywhere`), or moves on to the next beat. A headline, where the reference or the user calls for one, takes at most 3 lines per beat. A number stays with its unit or sign. Chinese and Japanese use `line-break: strict`; Korean, `word-break: keep-all`.
- **Real text**: every piece of on-screen text is real, readable content. Where text belongs, write the text; never a block, a line or a blur standing in for it.
- **Contrast**: every word reads against the picture it actually sits on. How text stands out - an outline, a shadow, a plate, or nothing - is the reference's: do what it does for the same kind of text. Where that look does not read over the user's footage, first move the text to a calmer part of the frame, and add a treatment only when no position works, taken from what the reference already uses where it can. Check it over a frame of the user's footage, as the reference style skill's caption matching does in its last step.
- **Time to read**: authored text, as opposed to captions, stays on screen for at least 1 s, and for at least one second per six Chinese characters or three English words.
- **Still while read**: once text has entered, it holds or drifts slowly. Bobbing, wobbling and looping motion is for graphics, never for words.

Why: text that is cut off, too small or unreadable against its picture fails at its one job, and no style is worth that. A rule that always added a shadow put one on a reference that had none, so readability is the floor and the treatment stays the look's.

### 3.3 One focus at a time

- One thing enters at a time: elements that arrive together enter one after another, in reading order.
- A beat's key element stands out by size, color or contrast.
- Text and graphics stay off faces: the speaker's, as the [framing skill](../../aip-framing/SKILL.md) measures it for an overlay, and any in B-roll or artwork.
- Cards, panels and rows on screen together share a center line or an edge; a card under the captions is no wider than them.
- A card's or ground's content fills about 70 to 80% of it, centered.
- The same kind of information keeps one style and one place across the edit: every number in one style, every label in one position. The edit uses at most two type families, the reference's where it shows them.

Why: the eye goes to motion, and two things moving at once split it. A style that changes from beat to beat makes the viewer learn the screen again.

### 3.4 A logo with text owns its beat

A logo that carries text, a wordmark or a mark set with a name, is itself a set of words: the same kind of element as a caption.

- In the beat where it appears, the logo is the only text on screen: the captions show no cue for that stretch and no other label shows. Such a beat usually lasts 1 to 2 s.
- When content follows the logo, such as a feature list or selling points, make it two beats: the logo alone first, then the content, with the captions back in the content beat.

Why: a logo and a caption are both words. Together, two faces and two weights compete for one glance, and the viewer cannot tell the brand from what the speaker is saying.

### 3.5 Layout variety

A **layout family** is where a graphic sits against the speaker and the frame and how its parts are arranged: a heading with a line of text over the speaker, a label or sticker beside the speaker, an object or icon card, full-cover type, a full-cover drawing or diagram, a split, a seat, a cutout of the speaker over a graphic, real imagery full frame. Graphics in one family differ only in their words or picture: eight title cards over the speaker are one family.

- No layout family carries more than about a third of the edit's graphic beats, or the reference's share where larger.
- The family changes at least every 10 s or so, unless the reference holds one family longer.
- A reference decides how each family looks, not which families the edit uses: one it never shows, built in its look, is in its style, except a seat or a cutout (section 2).
- A beat's layout follows the shape of its line: one idea centered, two things in opposite halves, a list, a progression along a path, one number big, compared values as a chart.

Why: one arrangement repeated beat after beat reads as a template filled in, every scene the same heading and text, and the viewer stops seeing new information once the screen stops changing shape.

### 3.6 Landscape

- Where captions do not run, text is selective: only a claim, a question or a takeaway; labels only name things.

## 4. Punch-in

- Its scale, speed and curve follow the reference. A hard or fast punch-in is never below 1.25x; a small eased push over one line may lean in less and is not a beat.
- Anchor it on the face: the eyes hold their height or rise slightly, never dropping toward the frame's center; eyes and mouth stay in frame, the top of the head may leave it.
- Hold it for at least a phrase, and return at a sentence boundary.
- This rule covers a push made for emphasis, hard or fast. A slow continuous push or pull over B-roll (Ken Burns) is exempt.

Why: below 1.25x a hard push does not read as deliberate camera language; it looks like a shake or a bad cut. A push that snaps straight back reads as a glitch.

## 5. Motion craft

- Every element has an entrance and an exit. The exit finishes before its beat ends, or the cut itself is the exit.
- An exit is quicker than its entrance.
- Moves and scales ease, never linear, unless the reference moves linearly.
- A still image never sits still: it carries a slow push, pull or drift for as long as it is on screen. No showcase shot is fully still for more than 2 s.

Why: a viewer never notices these until they are missing, and without them the edit reads as unfinished.

## 6. Effects by tier

Every treatment the edit adds belongs to one of three tiers, and its tier decides when it may be added.

**Tier 1, craft**: treatments the viewer does not read as effects but misses when they are absent: the reframes at jump cuts (section 2.3), staggered entrances (section 3.3), exits before the cut, eased moves and moving stills (section 5). They are always on, with curves and durations from the reference where it shows them.

**Tier 2, meaning**: treatments a line of speech calls for, each with a trigger you can find in the transcript. Where the reference has its own treatment for the same kind of line, use the reference's. Where it has none, use the default below, in the reference's palette, type and curves. Each one runs only on its trigger, and the same one never runs on two beats in a row.

| Trigger in the transcript | Default treatment |
| --- | --- |
| The word a sentence turns on: a verdict, a number, a "but" | A punch-in on the speaker, under section 4 |
| Sarcasm, self-deprecation, or a short aside | A monochrome aside: on the same speaker shot, a `grayscale(1)` filter effect host and a punch-in over the same words, from the sentence's first word to its last by the transcript's times, after which color and framing return |
| A quantity that is the point of the sentence | The number counts up to its value in one strong element (section 1) |
| An announced count, such as "three reasons" | Each item carries its index (1/3, 2/3, 3/3) in the same place |
| A quote from a named person or source | A quote card with the words and who said them; the captions show no cue while it is up, since it draws the phrase |
| The speaker points at part of an interface | A push in on that part (section 1) |

Why: a meaning treatment tells the viewer how to take a line. A monochrome push, for example, marks the line as stepping outside the talk, and the viewer hears the change of tone at once.

**Tier 3, signature**: treatments a viewer recognizes as a style: a flash, a shake, a whip, a glitch, a light leak, film grain, an RGB split, a speed ramp. These rules never add one. Flashes never exceed 3 a second. The reference or the user brings them; without a reference, the creative direction decides.

Why: a default that could add them put flashes and shakes on a reference that only cuts hard, and most strong references cut hard at nearly every boundary.
