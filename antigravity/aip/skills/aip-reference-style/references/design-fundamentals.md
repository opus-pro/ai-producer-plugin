# Design fundamentals

How each graphic is built so it looks designed. The reference decides how things look and move; these rules decide how a graphic is put together, and fill in only what the reference does not show. Sources are listed at the end.

## Let the box place its content

- Anything inside a box, tile, card, bubble or badge is laid out by that box: flexbox or grid, centred, with padding. Only the outer box is positioned on the frame; its children never get their own left or top in pixels.
- Size the content from its box: an icon or a text block fills at most 70-80% of the box's inner width and height, and the padding on opposite sides is equal (top as bottom, left as right) unless the reference offsets it.
- Parts stacked in one box (an icon over a label, two icons) sit one gap from the spacing scale apart, and the group is centred in the box, not its first part.
- Text in a drawn shape (a speech bubble, a sticker, a blob) sits in the shape's inner box: size the shape from the measured text, or draw the text box first and the shape around it. A tail or point is outside the inner box.
- A shape with a tail, a point or one heavy side looks centred when its body is centred, not its bounding box.

## Spacing, alignment, hierarchy

- One spacing scale per edit, multiples of 8 px at 1080 wide (4 for fine steps): 8, 16, 24, 32, 48, 64, 96.
- Parts that belong together share an edge or a centre line; the rows of a list repeat one height and one gap.
- One or two reading targets a frame and one hero, clearly the largest (about 1.5x the next size or more).
- One type family where the reference shows one; a second only where it makes a clear contrast.

## Lines and diagrams

- A line joining two parts is drawn inside the group that holds both, so they move together. It aims at each part's centre and stops at its edge, or runs to the centre under it.
- A dot or marker on a line or curve is placed from the path (`getPointAtLength`), never at coordinates of its own.
- A pin or label sits on the thing it names.

## Motion, where the reference does not set it

- Entrances slow into place, exits speed up as they leave, moves on screen ease at both ends; a spatial move is never linear.
- Durations: small parts (icons, badges, chips) 150-250 ms; cards and panels 200-400 ms; full-frame moves 400-600 ms; an exit about two thirds of its entrance. Past about 400 ms a small part feels slow.
- Stagger 50-100 ms an item, the whole cascade under 500 ms, the hero first; no more than about a third of the parts moving at once.
- Every entrance, move and exit finishes inside the graphic's host. A graphic lands readable while its words are said, then leaves fast.
- An overshoot only where the reference shows one, and no further than its own.

## Before each commit

Render each graphic at full size at its settled moment and look: content centred in its box with equal padding on opposite sides, nothing touching its box's edge, lines meeting the parts they join, one hero.

## Sources

- Carbon Design System, motion overview (duration tokens 70-700 ms; productive and expressive entrance, exit and standard curves): https://carbondesignsystem.com/elements/motion/overview/
- Material Design 1, duration and easing (enter 225 ms, exit 195 ms, over 400 ms feels slow; decelerate in, accelerate out): https://m1.material.io/motion/duration-easing.html
- LottieFiles motion-design skill (duration by element weight, exits 65-75% of entrances, stagger 50-100 ms and under 500 ms in all, the 1/3 rules, overshoot budgets): https://github.com/LottieFiles/motion-design-skill/blob/main/skills/motion-design/reference/timing-easing-tables.md
- Anthropic frontend-design skill (a clear type scale, one orchestrated moment over scattered effects): https://github.com/anthropics/skills/blob/main/skills/frontend-design/SKILL.md
- School of Motion, typography decisions (one element read first; one type family to start): https://schoolofmotion.com/blog/tiny-typography-decisions-motion-graphics
- 8-point grid (multiples of 8, 4 for fine steps): https://spec.fm/specifics/8-pt-grid
- Optical alignment (bounding-box centring corrected by visual weight): https://www.framer.com/academy/dictionary/optical-alignment
