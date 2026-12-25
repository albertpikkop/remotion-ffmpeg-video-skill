# Setup for this skill

Everything for all three skills, per machine, is in the shared
[SETUP.md in noguess](https://github.com/albertpikkop/noguess-prompt-skill/blob/main/SETUP.md). This skill
needs, from that list:

1. Node.js, the LTS installer from nodejs.org. Check: `node -v`.
2. FFmpeg. Mac: `brew install ffmpeg`. Windows: `winget install Gyan.FFmpeg`, then close and
   reopen the terminal. Check: `ffmpeg -version`.
3. Python 3. Mac has it (`python3 --version`). Windows: `winget install Python.Python.3.12`,
   check `py -3 --version`.

The skill scaffolds the Remotion project itself (`npx create-video@latest <folder> --blank`),
installs its packages and the render browser, and asks before each install. The first render
browser download is a few hundred megabytes and looks stuck for a minute; that is normal.

## Only for the Raw to Reel engine

A first video does not need this. The engine in `skills/remotion-ffmpeg-video/engine/` needs
more: Python 3.10 or newer with `numpy` and `Pillow`, and `faster-whisper` with the `large-v3`
model. The listening step uses `mobiuslabsgmbh/faster-whisper-large-v3-turbo` if it is
there and otherwise `large-v3`. The check of the finished video always needs `large-v3`. A Mac with the Xcode command line tools (`swiftc`) is needed for
iPhone HDR clips. The full list is in `skills/remotion-ffmpeg-video/engine/README.md`, under
the requirements table. The engine downloads nothing by itself: without a model it stops and says so. To let it
fetch the models once, set `RAW_TO_REEL_ALLOW_WHISPER_DOWNLOAD=1`.
