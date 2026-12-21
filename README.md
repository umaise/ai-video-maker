# AI Video Maker

Turn a folder of images and your own script into a narrated video for YouTube:
storytelling AI voiceover, synced captions, slow pan and zoom on every image,
fades between scenes, and optional background music.

## Setup on Windows

1. Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/)
   (tick "Add python.exe to PATH").
2. Install FFmpeg: open PowerShell and run `winget install Gyan.FFmpeg`,
   then open a new PowerShell window.
3. In the project folder:

   ```powershell
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

The voice uses Microsoft Edge's free neural voices, so an internet connection
is needed while the narration is recorded. No API keys are needed.

## Make a video from the command line

Put your images in a folder; they are used in file-name order (`01.jpg`,
`02.jpg`, ...). Write your script in a `.txt` file and leave a blank line
between paragraphs. Each paragraph is narrated over one image.

```powershell
python cli.py --images my_images --script story.txt --out story.mp4
```

Useful options:

| Option | What it does |
| --- | --- |
| `--format shorts` | 1080x1920 vertical video instead of 1920x1080 |
| `--voice en-GB-RyanNeural` | a different narrator (see `videomaker/settings.py`) |
| `--rate -15%` | slower or faster narration (default `-8%`) |
| `--music music/calm.mp3` | background music, looped and kept quiet under the voice |
| `--fit` | show whole images over a blurred background instead of cropping |
| `--no-captions` | turn captions off |

If paragraphs and images don't match: extra paragraphs share images, and with
more images than paragraphs the script is split into sentences.

An 8 to 10 minute video takes roughly 10 to 20 minutes to render on a typical
laptop.

## Tests

```powershell
python -m pytest
```

The tests use a stand-in voice, so they run offline.
