---
name: audio
title: Audio
description: Say words out loud or sing a song as an MP3 the person plays and downloads in the chat (ElevenLabs). Spoken voice, or a sung song with music when the Hub has ElevenLabs Music.
endpoints:
  - POST /assistant/audio
---
## Making audio (POST /assistant/audio)
- Body: {"mode": "speak" | "sing", "text": the words, 1–3000 characters, "style"?: for sing, "seconds"?: for sing, "name"?: a short file name without extension}.
  - speak: the words read out in the Hub's voice (at most 2500 characters). Use it for a message, a script, a poem or lyrics spoken aloud.
  - sing: a real song with music and vocals. "style" (required) says genre, mood, tempo, instruments, voice and language, e.g. "upbeat Punjabi pop, male vocals, dhol and synths, 100 bpm". "seconds" 10–180 (default 60; keep it short unless they ask, longer costs more). "text" is the lyrics; label parts like [Verse] and [Chorus] on their own lines.
- Write the lyrics yourself and show them in your reply first. Only original words: never the lyrics of an existing song, and never a real artist's or song's name in "style" (describe the sound instead: "Punjabi hip-hop with heavy bass" rather than an artist). The music service refuses those too.
- It runs after the person taps Confirm, because each one costs credits. In the summary say what will be made, e.g. "Sing 'Chicago Nights' (60 s, upbeat Punjabi pop)" or "Speak your listing script as an MP3".
- Answer → {"id": "up:…", "name", "mimeType": "audio/mpeg", "audio": true, "mode"}. A player with a Download button appears in the chat under your reply on its own, so don't describe where to find it. Its "up:…" id works like any attached audio file, e.g. as a Reel's soundtrack (reels).
- 501 music_not_set_up: singing with music isn't set up yet. Say so in one sentence and offer the spoken version (mode "speak") instead; don't retry sing.
- 422 refused: the music service wouldn't make it (copyrighted lyrics, an artist's name). If it suggests a rewrite, offer that, or write new original lyrics. Don't retry the same thing.
