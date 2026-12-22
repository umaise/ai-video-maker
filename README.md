# AI Video Maker

Turn a folder of images and your own script into a narrated video for YouTube:
storytelling AI voiceover, synced captions, slow pan and zoom on every image,
fades between scenes, and optional background music.

## Quick start on Windows

Double-click `run.bat`. The first time, it sets everything up (it installs FFmpeg
with winget if needed), then opens the app in your browser. You need
[Python 3.11 or newer](https://www.python.org/downloads/) installed first.

## Run it in VS Code

1. Install [Python 3.11+](https://www.python.org/downloads/) (tick "Add python.exe to PATH"),
   [VS Code](https://code.visualstudio.com/) and FFmpeg (`winget install Gyan.FFmpeg`).
2. In VS Code: **File > Open Folder** and pick the `ai-video-maker` folder.
   Install the Python extension when VS Code suggests it.
3. Open the terminal (**Terminal > New Terminal**) and run once:

   ```powershell
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

4. Press **F5** (or open **Run and Debug** and pick **Run AI Video Maker app**).
   The app opens in your browser. Press **Shift+F5** to stop it.

## Manual setup on Windows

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

## Make a video in the app

```powershell
.venv\Scripts\activate
streamlit run app.py
```

Your browser opens the app. Then:

1. Upload your images and paste (or upload) your script.
2. Click **Split into scenes**, then edit each scene's text, reorder or remove scenes.
3. Pick the narrator, speed, captions and music in the sidebar. **Hear a sample** plays the voice.
4. Click **Generate video**. The finished MP4 is saved in the `output` folder and can be downloaded from the page.

Put music files you use often in the `music` folder and they appear in the music list.

## Animation

Every video gets crossfades, captions where each word lights up as it is
spoken, and a soft vignette. For each scene you choose how the picture moves:

| Motion | Cost | What it looks like |
| --- | --- | --- |
| Pan and zoom | Free | Slow camera pan or zoom over the still image |
| 3D living photo | Free | A small AI model works out what is near and far, then the camera drifts so near things move more than far things |
| AI video clip | About $0.05 per scene | An AI video model makes the picture itself move (needs a Replicate token) |

The 3D living photo runs on your own computer with no account or token. The
first time you use it, the app downloads the
[Depth Anything V2 Small](https://huggingface.co/onnx-community/depth-anything-v2-small)
model (about 100 MB) into the `cache` folder. It adds roughly the scene's
own length to the render time.

For the paid AI clips, create a token at <https://replicate.com/account/api-tokens>
and paste it in the sidebar, or copy `.env.example` to `.env` and put it
there. Clips are cached so the same scene is never paid for twice. If the AI
service fails, that scene uses the free 3D effect instead.

## Updating without Git

Download the latest ZIP from GitHub (**Code > Download ZIP**), unzip it, and
copy everything into your existing `ai-video-maker` folder, replacing the old
files. Then in the VS Code terminal run `pip install -r requirements.txt`.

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
| `--quality 720p` | render about twice as fast at 1280x720 |
| `--format shorts` | 1080x1920 vertical video instead of 1920x1080 |
| `--voice en-GB-RyanNeural` | a different narrator (see `videomaker/settings.py`) |
| `--rate -15%` | slower or faster narration (default `-8%`) |
| `--music music/calm.mp3` | background music, looped and kept quiet under the voice |
| `--fit` | show whole images over a blurred background instead of cropping |
| `--no-captions` | turn captions off |

If paragraphs and images don't match: extra paragraphs share images, and with
more images than paragraphs the script is split into sentences.

Render time depends on your computer. As a rough guide on a laptop, an 8 to
10 minute video takes 15 to 40 minutes. Choose 720p and pan and zoom for the
fastest renders; 1080p with the 3D effect is the slowest.

## Tests

```powershell
python -m pytest
```

The tests use a stand-in voice, so they run offline.
