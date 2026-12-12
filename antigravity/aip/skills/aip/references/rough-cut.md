# The rough cut

This is the [rough cut](../SKILL.md#rough-cut) in more detail. Read it before you write the speaker clips of a new cut, and when a request changes how much of the speech is cut. What the clean-up removes is in the skill; nothing here changes it.

## Takes

The clean-up cuts a line the speaker abandoned or said again, on the first pass: keep the last complete, fluent take at the speaker's normal voice and cut the earlier ones. Compare the takes by what they say and by how they sound: read them with `get_transcript` before you write the speaker clips. When it can measure the sound, each page carries `audio`: `voice_db` is the speaker's normal level, and `quiet` lists the segments well under it, `rel_db` saying how far. `voice_db` is null when there is too little speech to tell a normal level. `events` names the sounds the transcription heard, in source time.

- A quiet take of a line the speaker then says at the normal voice is a whispered rehearsal. Cut it, and never keep it in place of the full-voice take.
- A quiet line with no full-voice take is content said softly. Keep it, unless it is plainly an aborted practice read: it trails off, or the speaker comments on it.

## The user's own words

The user's words outrank the setting, and the newest ask wins.

- Asked to keep the whole video, not to cut anything, or for no rough cut: `off`. Every second of the source stays, in order.
- A named part to keep or to remove binds as said.
- A plain ask to rough cut or clean up is this clean-up. An ask for a tighter cut is editorial scope: also cut what the user's words point at, such as repeated points or a tangent, and keep the speaker's meaning.
