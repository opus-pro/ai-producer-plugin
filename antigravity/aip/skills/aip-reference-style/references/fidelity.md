# Copying a reference closely

This file is for a reference the user brings, read as [reading a reference](read-reference.md) says. Read it before you pick the caption kit, and again before you build the captions and graphics. A preset's whole pack was matched when it was built: its `style.md` and templates stand in for this file. A reference of stills takes what its stills show, with no entrances or motion.

## List what the reference shows

Write these in a working file while you read the contact sheets, before you pick the kit:

- **Caption and hook looks.** Every distinct look the captions and the hook show, each with its seconds, its words there and what sets it apart: face, colour or gradient, glow, shadow, edge light, case. A colour with a glow and the same colour without one, or a rounded face and a sharp one, are two looks. Check a look the sheets leave unclear on its strip or keyframe. Each caption look is one of the distinct treatments the kit pairs, as [the caption kit](read-reference.md#the-caption-kit) says, and every look on the list shows on at least one caption or hook line of the edit whose words fit it.
- **Graphic runs.** Each run of shots that are neither the speaker nor inserted footage, with its seconds, what it means there, and which parts of its look carry: ground, palette, type, stroke, corners, glow, shadow, texture, light, entrance and exit. What a run depicts (its subject, its situation, how it was filmed) never carries, only how it is drawn.
- **Caption grouping and entrances.** Once the kit is made, write each caption treatment's grouping in `caption-kit/grouping.md`, so the caption match, which reads only the kit, has it: the words a line holds (most often, and at most), the lines a caption builds before it clears, so the words one caption holds, how the words arrive (one by one, a line at a time, or the whole caption at once), how each line sits against the one above (centred, flush left, stepped, overlapping), which line takes the emphasis, and the case. Add how each line enters, read on its strip and the kit's entry row from the last frame before it appears: a type-on (its letters over its time), a word-by-word reveal, a fade or a pop, and its baseline rise (what rises, the line, each word or each letter; how far below its place it arrives; how long it takes to land; its ease). Pick at least one kit pair that shows a full stack.

## Plan

- Each graphic row of the [beat plan](../SKILL.md#plan-the-beats) names the reference second whose look it takes, a graphic run's shot where the reference has one; a graphic with no such second is not built. The look brings no meaning the user's line lacks: no outline, dash, frame or shape that nothing in the line calls for.
- The opening copies the reference's opening devices with the user's words, never a body caption's look in their place: cut-out letters stay cut-out letters, each of the user's letters on its own scrap, taking the reference's paper colours, tilts and sizes in turn; a plate stays a plate; a handwritten tag stays handwritten. Read each scrap's paper and letter colour on `--visuals` frames.
- The caption rows hold as many words a cue as one caption holds in `grouping.md`, set as [How many words a cue shows](../../aip-dynamic-caption/references/writing-captions.md#how-many-words-a-cue-shows) says, and each cue splits into lines as the grouping does, at a phrase boundary, never past a line's most.

## Captions, exactly

- Every caption copies the reference's face (or the closest licensed match), size, colours and gradients, glow, edge light and shadow, weight, case, grouping, how its lines sit against each other, where the block sits, and how each line enters, rises and leaves. The user's video decides only the words and which of them take each look; a look the reference gives a word or two stays that rare, on the words the user stresses most.
- Size: at least the reference's, never shrunk to fit a band or a ground; a line too long for it within the safe area's width is as large as that width allows. Place: centred where the reference's block centres, its top within 5% of the frame's height of the reference's, further only to clear the face. Colours keep their hue, lightness and glow: never shifted to gain contrast.
- Each differently styled line of a block (a lead line, a main line, an accent word) is its own part, matched on its own. Copy the lines' tops, gaps and overlaps with absolute tops or negative margins, never a line height that opens a gap the reference lacks; a stroke that rises into the line above draws over it. Never stack more lines than the reference does: a longer phrase becomes the next block.
- Entrances follow `grouping.md`:
  - A type-on arrives letter by letter at the reference's pace, each letter its own span, a gradient clipped to the text set on each span; never the word scaling, sliding or blurring in.
  - A word-by-word reveal shows each word whole, as its own span, on its spoken sound.
  - The baseline rise is copied: what rises, how far, how long, and its ease.
  - Every entrance ends within half its word's time on screen, keeping its kind and ease: a word held shorter than the reference's entrance takes a shorter one, and a type-on whose line holds under twice the reference's typing time types faster.

## Text that reads less than on the reference

- Where text reads less than on the reference, every text in the edit, captions and graphics alike, takes the same subtle dark drop shadow, `filter: drop-shadow(0 2px 8px rgba(0,0,0,0.45))`, written before any glow in the same filter, never on some lines alone. Never a moved block, a smaller size, another colour, or a plate or scrim the reference lacks.
- For the edit's text this replaces the aesthetic rules' contrast step (section 3.2): no move to a calmer part of the frame and no other treatment.

## Motion inside a held graphic

- A held graphic moves as the reference's does while it holds, read on `--visuals` frames one frame apart:
  - a boil (outlines redrawn every frame) is one path per stroke or shape whose outline swaps among 3 wobbled forms every frame, its points moved within 1.5 px, set with `tl.set(path, { attr: { d } })`;
  - a step holds each pose as many frames as the reference's (3 to 8), then jumps, with `steps(1)`, never a smooth tween;
  - a drift keeps the reference's turn, zoom or drift a frame.

  Never copies of an element laid out or toggled in turn: one out of place blinks in the player. What the element draws never carries, only how it moves.
- A flicker (opacity dipping to 60% of its level or lower and back) goes only where the reference's line there is seen to blink, frame by frame; otherwise on at most one line of that look, or none, never on every line of it.

## Craft

- A screen grid, scanlines or a vignette is one full-frame composition on the top track for the whole edit, only where the whole reference shows it; one that only some shots carry (a grid on its screen recordings) belongs to those shots and is not built.
- A speaker cut free of a card (the room receding into a card, the head crossing its top edge) is the framing skill's [cutout pop](../../aip-framing/references/cutout.md).
- Text behind the speaker is placed against the user's head, from `frame_speaker`'s head top, not at the reference's pixels: the head covers at most the bottom of its letters.
- Letters the reference softens past the video's own sharpest edges take `blur()` first in their filter, so shadow and glow fall from the softened letters; crisp letters stay crisp.
- Boiling letters (outlines moving frame to frame while the line holds its place) jitter by stepping each letter's `left` and `top` (`position: relative`), about as far as the reference's edges move and at least 0.7 px, since text draws on whole pixels. Never an SVG displacement filter, which the player does not draw, and never a transform on a letter filled through `background-clip: text`, which drops out of the player's picture. A line that holds its form takes no jitter.
- A glow is one glow layer; a dark shadow on the same text goes before it in the same filter, never after.
- An uneven light leak is a composition holding a soft gradient that enters from the edge the reference's enters from, in its colour, blended `screen` on its host, over the speaker's footage at a cut; never over a dark card or a black frame, where screen shows only a dim smudge.
