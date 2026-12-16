# "Ask Me" - desktop app for short Hebrew videos

## Goal
The user is a solo emotional-eating coach in Israel. She runs her clinic entirely alone, from home and on Zoom. Her ideal clients are women aged 30+ who want to learn to listen to themselves. Clients reach her only by word of mouth.

She dislikes marketing, will not be filmed, finds technology hard and has no budget. She types one question people ask her and a short answer. The app makes a vertical video of about 20 seconds in which her comic character answers in Hebrew, in her voice and style. She can also export an image post.

**What makes it hers:** her personal writing voice, her own character and her home's colors. If a choice makes the result more generic, it is the wrong choice.

This is a one-day competition build. One simple flow that always works beats extra features.
**No new features after 18:30. Competition ends at 20:00.**

## Language rules
- Code, comments, commits and this file: English only
- Everything the user sees: Hebrew, right-to-left
- Keep all UI text in `ui/strings.he.json`. Do not hardcode Hebrew in Python or JS.
- Read and write all files as UTF-8

## Target computer
- ASUS Vivobook S 14 Flip, model TP3402VA: Windows 11, 13th gen Intel CPU, integrated graphics, 14-inch touchscreen
- RAM and exact CPU are NOT confirmed (8 or 16 GB). Assume 8 GB.
- No NVIDIA GPU: never require CUDA
- Do NOT run a local text model, image model or video model on it
- Allowed locally: ffmpeg and frame drawing
- Touch-friendly: buttons at least 48 px high, nothing that needs hover or right-click
- Must look right at 1920x1200 with 125% and 150% Windows scaling
- The build machine is a different, stronger laptop. Working there does not prove it works here.

## The only user flow
1. She types the question (shown on screen) and everything she wants to say, in her own words.
2. She records herself reading it (record button, or choose a file).
3. She picks a background and a pose, then presses one big "Create video" button.
4. She watches the preview and saves an MP4 or PNG to the desktop.

Nothing is posted automatically. She always approves first.

**The app never writes text for her** (decided 16 Dec, replacing the Gemini script step).
Captions and the post use her typed words exactly. Nothing is sent to the internet.
The Gemini, script-rule and offline-script sections below are no longer used.

## Tech
- Python 3.12 in a virtual environment (`.venv`). Libraries are pinned in `requirements.txt`; install with `pip install -r requirements.txt`
- pywebview window, plain HTML/CSS/JS (no framework, no build step)
- Gemini API free tier for the script. Model names live in `settings.json`, never in code. The API key lives only in `.env`.
  - `main_model`: a Flash model, for real use (roughly 20 free requests a day)
  - `dev_model`: a Flash-Lite model, for testing and as automatic backup (roughly 500 a day)
  - Limits can change. On error 429, switch to the backup, then to the offline script below.
- ffmpeg: 1080x1920, 24 fps, H.264, AAC
- PyInstaller in folder mode (not one-file), with ffmpeg and the font files bundled

## Files
```
main.py              window + functions exposed to JS
script_writer.py     Gemini call, rule checks, retry, offline script
video_maker.py       frames, mouth movement, ffmpeg
voice.py             record or choose a file, convert to WAV
ui/                  index.html, style.css, app.js, strings.he.json
assets/character/    <set>_closed/_half/_open/_blink.png for talking sets plain, tea, idea
assets/poses/        wave think listen tea idea invite heart (.png)
                     (all made by tools/process_art.py from the raw art; raw files stay untouched)
assets/backgrounds/  bg_room.png bg_plain.png bg_accent.png
assets/fonts/        font files (the app must not load fonts from the internet)
assets/voice/        her_voice.wav
prompts/             voice_guide.md (her style, sent with every request), examples.md
docs/                voice_analysis.md (full analysis of her recordings; reference only, never sent to Gemini)
theme.json           colors and fonts
settings.json        model names and other non-secret settings (committed)
.env                 GEMINI_API_KEY=... (never committed; created by hand)
demo/                one finished example that works offline
output/
```
If an image is missing, generate a simple placeholder with the same name and size, so art can be replaced later without code changes.

## Character and images
- Character images: 1080x1920 PNG, transparent background, identical alignment
- If art arrives on a green background, remove the green with a small script in `tools/`
- The character looks her real age: silver strands, laugh lines, big dark curls. Never apply smoothing, slimming or beautifying.
- Glasses: follow the approved master image. All images must match it.
- Use her home only as color and mood inspiration. Do not copy the paintings on her walls.

## Theme
Warm cream background with coral, teal and sage, taken from her living room. The accent should catch the eye without feeling aggressive. These are placeholders until the style guide is approved:
```json
{
  "bg": "#FBF4E9", "bg2": "#CFDAD0", "text": "#2E2A27",
  "neutral": "#D9D2C7", "accent": "#E4572E", "support": "#2F7F79",
  "title_font": "Rubik", "caption_font": "Rubik"
}
```

## Script rules (in the prompt AND checked in code where possible)
**Voice**
- She sounds like a close friend thinking out loud at her kitchen table, never a therapist or a content creator. Details in `prompts/voice_guide.md`.
- Warm, direct, spoken Hebrew with short sentences, as if talking to one person
- Calm and quietly firm, sentences that settle downward. Ends by handing a question back to the listener.
- She speaks about herself in first person feminine. She addresses the audience in plural, as in her own posts.
- Compassionate and honest, sometimes a little funny. Never salesy, never preachy.
- Load `prompts/voice_guide.md` and 3 of her posts from `prompts/examples.md` into every request

**Structure (45-55 words in total)**
- Question on screen (up to 10 words) / one understanding sentence / one idea in 2-3 sentences / one gentle invitation to notice something
- Return JSON: question, acknowledge, idea, invitation, pose

**Never include**
- Weights, calories, BMI, clothing sizes, diet advice or weight-loss promises
- Diagnoses, guilt, fear, or promises of results
- Her personal weight or diet history, unless she typed it herself in this request
- Invented facts or stories about her or her clients

**Checks**
- Ready to read aloud: no slashes, no abbreviations with dots, no digits, no emojis or hashtags, no exclamation marks
- If a check fails, rewrite up to 2 times, then show the best version with a small note
- If the input mentions self-harm, starving, purging or immediate danger, do not create a video. Show a kind message suggesting that she answers that person directly and refers them to a professional.
- Show a short reminder near the text box: do not type names or details of clients. Free-tier text may be used by Google to improve its products.

**Offline script**
If there is no internet or no quota left, build the script from her own typed words using the same structure, with no AI. The video must still work.

## Video
- Mouth: measure audio volume per frame. Quiet = closed, medium = half, loud = open. Smooth it so it does not flicker.
- Set the quiet/medium/loud levels from her own recording (percentiles), not fixed numbers, because she speaks softly. Mouth stays closed during her pauses and breaths.
- Caption timing: change captions at her pauses in the audio, not at equal time slices, because her pace changes within a clip.
- Blink every 3-5 seconds. Add a very small bounce and a slow zoom.
- Hebrew text: draw titles and captions in an HTML canvas with `direction = "rtl"`, save them as transparent PNGs, and overlay them. Do not draw Hebrew with ffmpeg drawtext or Pillow.
- Captions: one short phrase at a time, large, inside the safe area
- Keep memory low: send frames to ffmpeg one at a time, never hold the whole video in memory
- Show progress and allow cancel. Measure the creation time on the target laptop.

## Image post
- Draw the whole post (background, character, question and text) in an HTML canvas in the UI, with `direction = "rtl"`
- Size 1080x1350 (portrait, 4:5). Export it with `canvas.toDataURL("image/png")` and pass it to Python only to save it to the desktop
- No Python image drawing for the post. Wait for the bundled fonts to load (`document.fonts.ready`) before drawing.

## Voice
She records herself reading the script (record button, or choose a file). This must work every time. The result is a WAV file. Accept WhatsApp `.ogg` files and convert them with ffmpeg.

Her recordings are quiet, slow and natural (see `docs/voice_analysis.md`):
- Keep her breaths, pauses and small resets ("רגע"). Never cut pauses inside the recording; trim only long silence at the start and end.
- Her volume varies a lot, from near-whisper to normal. Normalize loudness with ffmpeg `loudnorm` before making the video.
- She may add or change words while reading. That is fine: never reject a recording because it differs from the script.
- Recording screen tip, in simple Hebrew: read slowly, like talking to a friend; it is fine to stop and start a sentence again.

## UI
- Large text and one main action per screen
- No technical words. Errors say what to do next.
- Never freeze the window. Run AI and video work in a background thread.
- Save her draft automatically, so closing the window loses nothing

## Build order - finish, run and commit each step before the next
1. Window opens, sample script, placeholder character
2. Real Gemini script with style buttons, editing and the offline script
3. PNG image post, drawn on the canvas  <- first demo
4. Video with recorded voice, mouth movement and captions  <- main demo
5. Real art and theme
6. PyInstaller build, tested on the Vivobook. Do this by 18:00.
7. Ready to ship: desktop shortcut, app icon, Hebrew app name, no console window, and every item in "Done means" checked on the Vivobook

If time is short, cut in this order: extra poses, extra backgrounds, zoom and bounce. Never cut step 4 or step 6.

## Done means
- She can make one video alone, without help, from opening the app to a saved file
- It works on the Vivobook from the desktop icon, with no Python installed
- It still makes a video with Wi-Fi turned off
- The saved demo in `demo/` plays offline

## Not in this version
Automatic posting, accounts, login, scheduling, analytics, AI video generation, local text models, voice cloning or AI voices, extra settings screens

## Secrets
- Secrets go only in `.env`, read with python-dotenv. Never in code, settings.json, logs, error messages or the UI.
- `.env` is in `.gitignore` and is never committed. It holds one line: `GEMINI_API_KEY=...`
- The PyInstaller build never bundles `.env`. On her laptop, `.env` sits next to the app's .exe and is created by hand during setup.
- If the key is missing, the app still works with the offline script and tells her simply that AI writing is off.
- Restrict the Gemini key in Google Cloud to the Gemini API only.

## Working rules for Claude Code
- Use mock Gemini answers while building the UI, because free requests are limited
- Do one step at a time, then stop and show how to run it
- Ask before adding a dependency or a feature that is not listed here
- Ask before creating or changing any asset (images, characters, backgrounds, fonts, icons) or the graphic language (colors, layout, typography, style). Propose first, then wait for approval.
- Never commit `.env`, her voice files, her photos or `transcription.md`
