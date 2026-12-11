# Starting one project from several videos

Read this when `start_transcribe_project` lists a `video_refs` argument and the user gives you more than one video for one edit. When the tool lists no `video_refs`, the service cannot start from several videos yet: start from one video as the [AI Producer skill](../SKILL.md) says, and tell the user which one you started with.

Several videos the user gives for one edit make one project: interviews to cut together, takes of the same talk, or a set of clips of equal weight. Start a separate project for each only when the user asks for separate videos. One project holds at most 5 GB of videos and files together, so add up the files' sizes as soon as you know them: before you upload them, or, when the user picked them in an upload card that uploaded them already, before you start. When they come to more, tell the user what they come to and ask how to split them across projects before you upload or start any.

## Order

The first video is the project's main video. It is the only video `frame_speaker` measures: a window on a later video comes back unmeasured in its `refused[]` while the rest are measured, so frame that span by hand. The first video is always transcribed and always in the first draft: `transcribe: false` or `place: false` on its entry is refused. So list the main speaking video first, the one whose speaker the edit frames, even when the user gave it later.

The first draft plays the videos one after another in the order of `video_refs`. After the first video, keep the order the user gave them in: when the user names an order, by numbering, by the words they use or by file names that count up, use that order. Do not ask about the order otherwise. This order is the first draft's, not the finished edit's: clips with little or no talking are reordered by their picture, as [a montage of the user's clips](montage.md) says.

A later video the user calls B-roll or a cutaway, or one meant to cover the speaker rather than play after them, takes `"place": false`: it is prepared and stays in the project, out of the first draft. Give it `"transcribe": false` too when it has no speech worth captioning (below). A later video plays by its `path` in the editing script's `sources` list (`public/sources/<id>.mp4`), in place of the speaker or over them. In place of the speaker, `place_source_video` puts the whole video at the end of the cut, or between two clips as [a video the user adds](later-video.md#once-it-is-added) says, and a part of it plays anywhere as a speaker clip pair whose video `src` is that path and whose audio `src` is the same path ending in `.mp3`, replacing the speaker's seconds it covers. To cover the speaker with a few seconds of a later video while the narration keeps playing, add a muted root clip on its own track whose src is that video's path from the editing script's sources list (public/sources/<id>.mp4): `<video id="<unique>" class="clip" data-track-index="<n>" src="public/sources/<id>.mp4" data-start data-duration data-media-start muted playsinline data-volume="0">`, with data-media-start plus data-duration inside that video's length. Give it a unique `id` and style it by its class or `id`, never by `[data-track-index]`; it follows a cut of the speech unless its track is listed in `#stage`'s `data-sync-off-tracks`, as the [composition contract](../../aip-composition/SKILL.md) says. Do not use a speaker clip pair for this: a speaker clip replaces the speaker's sound as well as the picture.

## Upload and start

A project holds at most 20 videos. When the user gives more for one edit, ask them which to keep, or whether to split them across projects, before you sign any upload.

1. Sign one upload per video with `sign_upload`, each with that file's own sha256 and size, in the turn the footage arrives.
2. PUT every file to its own target, together: the host's background execution, or [upload_batch.py](../scripts/upload_batch.py) given every file at once. A failed or interrupted PUT is sent again to the same target, as for one video.
3. When every PUT has finished, call `start_transcribe_project` once. `video_ref`, `sha256` and `filename` are the first video's. `video_refs` lists every video in order, each as `{video_ref, sha256, filename}`, plus `"transcribe": false` on a later video that needs no transcript (below), and its first entry repeats the first video.

Pass `aspect_ratio` only when the user asked for a ratio or a shape (vertical, square, landscape, or a platform that sets one), never one you pick, not even the first video's. When the videos were shot in different orientations and the user named none, leave it out and name none in the prompt. When the answer is `canvas_choice_needed`, nothing has started and it lists the canvas options: ask the user as that answer says, then start again with the one they choose.

## Videos with no talking

Transcribing a video costs time, and for a long project money, so transcribe only the videos whose words the edit needs. A later video the user calls B-roll, a cutaway, an establishing shot, or a clip with no talking, or one they say has no speech, takes `"transcribe": false` in its `video_refs` entry. Decide from the user's words, never from the file name or a guess at what the picture shows; when they say nothing about a video, leave `transcribe` out and it is transcribed.

A video started without a transcript still plays and cuts like any other, but has no captions and no words to cut by. When the user later wants its words (captions on it, or cutting it by what is said), call `start_source_transcript` with the project and that video's `source_id`, then wait for its `task_id` with `wait_task`. The video must already play in the cut. When it does not, place it first only if the user wants it in the edit; if they only want to know what is said in it, tell them it can be transcribed once it is in the cut, and ask before you change the cut. A repeat call while it runs, or once the video is transcribed, starts nothing; after a failed run, fix what its error names, then call it again: its answer says whether a new run started.

When most of the first draft has no speech, the start's `speechless_videos` says so, and the edit is [a montage of the user's clips](montage.md), unless the user wants words kept from a video with speech (a quote, a line to caption): choose those from its transcript first.

When most of the first draft has no speech, as the start's `speechless_videos` says, or the user asks for a reel or montage of clips whose words the edit does not need, read [a montage of the user's clips](montage.md) before you plan; words the user wants kept from a video with speech (a quote, a line to caption) are still chosen from its transcript first.

`get_transcript` on such a project lists every video under `sources` with its `transcript_state` and says whether the transcript is `complete`. `not_requested` means the video was never transcribed, not that nobody speaks in it: do not tell the user a video has no speech unless its state is `no_speech`, and never describe a transcript with `complete: false` as the whole project's.

The service checks every video by the rules one video meets, including the length limit for each file, and starts the project only when every video passes. Read what preparation costs from `get_pricing`, as the skill says for one video.

## A refused video

A refusal about one video names it: its position (`source_position`) and `filename` lead the error, and the rest of the refusal is the one that video would get alone. Nothing was started, claimed or held, so there is no project to clean up.

Tell the user which video was refused and why, in one sentence each. Then fix what the refusal names, for example by uploading that file again, and send the whole start again with every video. Leave a video out only when the user agrees, and never start from part of the set without saying so.

A refusal for the whole set, `project_bytes_over_budget`, names no video: together the videos come to more than one project holds. Tell the user what they come to, as its `error` says, and offer to split them across projects or to send smaller files. Start a project from part of the set only once the user has said which videos go into it, and start the rest the same way, as their own project.
