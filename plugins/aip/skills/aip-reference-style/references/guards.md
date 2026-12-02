# Guards against visible defects

Read this before you write any caption or graphic timeline, and check each composition against it before each commit. Each line is a way an element shows wrong in AI Producer's player or its export while a still frame looks right.

## Showing and hiding

- Keep an element hidden in its CSS until its time, show it with `tl.set(el, { visibility: "visible" }, at)`, and move it with a separate `fromTo` holding `immediateRender: false`. A `from` or `fromTo` whose from-state shows the element draws it on the first frame: every cue at once.
- A part nested in an element the timeline shows and hides (a word in its cue, a line in its group, a label in the card or view it swaps out) is shown with `visibility: "inherit"` or by its opacity, never `"visible"`: a child set visible stays on screen after its holder hides, under whatever takes its place.
- A video, or an element timed by `data-start`, is shown and hidden by its own opacity, never its own visibility, which the export does not keep. A timed `<div>` never sits in a wrapper hidden by visibility: hide that wrapper by opacity.
- Nothing hidden is shown by a tween's start values alone (a `fromTo` whose from-values show it while its end values leave opacity and visibility out): the web player skips them and the export shows them. Show it with a `set` first, or put its opacity in the end values.
- Every element stays on screen from its entrance to its exit, frame after frame: never copies laid out or toggled in turn (a boil swaps one element's outline), and never a staggered `fromTo` that draws an element in its CSS state before its own tween starts and then hides it.

## Drawing

- A line that draws on by its dash starts fully hidden: its `stroke-dasharray` and `stroke-dashoffset` are at least its full length (`getTotalLength()`, or its `pathLength` where it sets one). A shorter dash repeats along the line and shows its next piece before the line draws. A gauge resting part-way along its ring is fine.
- Every space between words shows: words laid out as flex or grid items, or each in an inline-block, lose the spaces between them, so give the line a gap of the reference's word space or keep each space inside a word's span.
- Every layer of a graphic is seen: a layer of a stack (in 3D or under a card) sits in front of what would cover it, or the stack is offset so each layer's edge shows. A card or container enters already holding its subject (its title, picture, chart, or the things its line names) and holds it to its exit, never a ground, frame, ring or window waiting for what fills it.
- A word counts as shown only when all its letters show at once while it is on screen: the frame's edge, a `clip-path`, a mask or an `overflow: hidden` box cuts it as surely as an entrance that outlasts it.
