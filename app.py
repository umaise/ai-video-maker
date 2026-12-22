"""AI Video Maker: the upload app.

Run with:  streamlit run app.py
"""

from __future__ import annotations

import hashlib
import tempfile
import time
import uuid
from pathlib import Path

import streamlit as st

from videomaker import VOICES, VideoSettings, make_video
from videomaker.animate import AnimationError, ReplicateAnimator, check_token, get_token
from videomaker.script import Scene, build_scenes
from videomaker.settings import DEFAULT_VOICE, EFFECTS
from videomaker.voice import EdgeVoice

ROOT = Path(__file__).parent
OUTPUT = ROOT / "output"
MUSIC = ROOT / "music"
WORDS_PER_SECOND = 2.3  # storytelling pace at the default rate
SAMPLE_LINE = "Long ago, in a quiet village by the sea, a story began."

st.set_page_config(page_title="AI Video Maker", page_icon="🎬", layout="wide")


def state():
    ss = st.session_state
    if "workdir" not in ss:
        ss.workdir = Path(tempfile.mkdtemp(prefix="videomaker_ui_"))
        ss.images = {}  # upload id -> saved path
        ss.scenes = []  # list of {"id", "image", "text"}
        ss.last_video = None
    return ss


def save_uploads(files) -> list[Path]:
    ss = state()
    paths = []
    for f in files:
        data = f.getvalue()
        key = hashlib.sha1(data).hexdigest()[:12]
        if key not in ss.images:
            p = ss.workdir / f"{key}_{Path(f.name).name}"
            p.write_bytes(data)
            ss.images[key] = p
        paths.append(ss.images[key])
    return paths


def move(i: int, step: int) -> None:
    scenes = state().scenes
    j = i + step
    if 0 <= j < len(scenes):
        scenes[i], scenes[j] = scenes[j], scenes[i]


def remove(i: int) -> None:
    state().scenes.pop(i)


def fmt_minutes(seconds: float) -> str:
    m, s = divmod(int(round(seconds)), 60)
    return f"{m}:{s:02d}"


ss = state()
st.title("AI Video Maker")
st.caption("Upload images, paste your script, and get a narrated video for YouTube.")

# ---------- Settings ----------
with st.sidebar:
    st.header("Settings")
    fmt = st.radio(
        "Format",
        ["landscape", "shorts"],
        format_func=lambda f: "YouTube video 16:9" if f == "landscape" else "YouTube Shorts 9:16",
    )
    quality = st.radio(
        "Quality",
        ["720p", "1080p"],
        format_func=lambda q: "720p HD (about twice as fast)" if q == "720p" else "1080p Full HD (slower)",
        help="720p looks good on YouTube and renders much faster on a laptop.",
    )
    labels = list(VOICES)
    default_label = next(k for k, v in VOICES.items() if v == DEFAULT_VOICE)
    voice_label = st.selectbox("Narrator", labels, index=labels.index(default_label))
    rate = st.slider("Speaking speed", -30, 20, -8, step=1, format="%d%%",
                     help="Storytelling sounds best a little slower than normal.")
    rate_str = f"{rate:+d}%"
    if st.button("Hear a sample"):
        sample = ss.workdir / f"sample_{uuid.uuid4().hex[:6]}.mp3"
        try:
            with st.spinner("Recording sample..."):
                EdgeVoice(VOICES[voice_label], rate_str).synthesize(SAMPLE_LINE, sample)
            st.audio(str(sample))
        except Exception as exc:
            st.error(f"Could not reach the voice service. Check your internet connection.\n\n{exc}")

    captions = st.toggle("Captions", value=True)
    image_mode = st.radio(
        "Images",
        ["fill", "fit"],
        format_func=lambda m: "Fill the frame (crop)" if m == "fill" else "Show whole image (blurred edges)",
    )

    st.subheader("Music")
    tracks = sorted(p for p in MUSIC.glob("*") if p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"})
    choice = st.selectbox("Background music", ["None", "Upload a file"] + [t.name for t in tracks])
    music_path = None
    if choice == "Upload a file":
        up = st.file_uploader("Music file", type=["mp3", "wav", "m4a", "ogg"])
        if up:
            music_path = ss.workdir / f"music_{up.name}"
            music_path.write_bytes(up.getvalue())
    elif choice != "None":
        music_path = MUSIC / choice
    music_volume = st.slider("Music volume", 0, 40, 12, format="%d%%", disabled=music_path is None) / 100

    st.subheader("Motion")
    default_effect = st.selectbox(
        "How pictures move",
        list(EFFECTS)[:2],
        index=1,
        format_func=EFFECTS.get,
        help="3D living photo uses a free AI model on your computer to make near things "
        "move more than far things. It takes a bit longer to render. You can change "
        "it for each scene below.",
    )
    if ss.scenes and st.button("Use this for all scenes"):
        for sc in ss.scenes:
            sc["effect"] = default_effect
            st.session_state.pop(f"fx_{sc['id']}", None)
    st.caption("Optional paid extra: an AI video clip for chosen scenes (about $0.05 each).")
    token = st.text_input(
        "Replicate API token (optional)",
        value=get_token() or "",
        type="password",
        help="Get one at replicate.com/account/api-tokens, or save it in a .env file "
        "as REPLICATE_API_TOKEN=... so you don't have to paste it each time.",
    )
    if token and st.button("Check token"):
        try:
            st.success(f"Token works (Replicate account: {check_token(token)}).")
        except AnimationError as exc:
            st.error(str(exc))

# ---------- 1. Images and script ----------
left, right = st.columns(2)
with left:
    st.subheader("1. Images")
    files = st.file_uploader(
        "Upload images (they start in file-name order)",
        type=["jpg", "jpeg", "png", "webp"],
        accept_multiple_files=True,
    )
    images = save_uploads(sorted(files, key=lambda f: f.name)) if files else []
    if images:
        st.caption(f"{len(images)} images")
with right:
    st.subheader("2. Script")
    txt = st.file_uploader("Upload a .txt script, or paste it below", type=["txt"])
    if txt is not None and st.session_state.get("_loaded_txt") != txt.name:
        st.session_state.script = txt.getvalue().decode("utf-8", errors="replace")
        st.session_state._loaded_txt = txt.name
    script = st.text_area(
        "Script (leave a blank line between paragraphs; each paragraph is one scene)",
        key="script",
        height=260,
    )
    words = len(script.split())
    if words:
        st.caption(f"{words} words, about {fmt_minutes(words / WORDS_PER_SECOND)} of narration")

if st.button("Split into scenes", type="primary", disabled=not (images and script.strip())):
    ss.scenes = [
        {"id": uuid.uuid4().hex[:8], "image": sc.image, "text": sc.text, "effect": default_effect, "prompt": ""}
        for sc in build_scenes(script, images)
    ]

# ---------- 3. Scenes ----------
if ss.scenes:
    st.subheader("3. Scenes")
    st.caption("Edit the text for each image, reorder scenes, or remove one.")
    for i, sc in enumerate(ss.scenes):
        with st.container(border=True):
            c1, c2, c3 = st.columns([2, 6, 1])
            c1.image(str(sc["image"]), width="stretch")
            sc["text"] = c2.text_area(
                f"Scene {i + 1}", value=sc["text"], key=f"text_{sc['id']}", height=110
            )
            secs = len(sc["text"].split()) / WORDS_PER_SECOND if sc["text"].strip() else 3
            c2.caption(f"about {fmt_minutes(secs)}")
            a1, a2 = c2.columns([2, 3])
            choices = list(EFFECTS) if token else list(EFFECTS)[:2]
            current = sc.get("effect", "pan_zoom")
            if current not in choices:
                current = "depth_3d"
            sc["effect"] = a1.selectbox(
                "Motion", choices, index=choices.index(current), format_func=EFFECTS.get,
                key=f"fx_{sc['id']}",
            )
            if sc["effect"] == "ai_video":
                sc["prompt"] = a2.text_area(
                    "Action: what should happen in this scene?",
                    value=sc.get("prompt", ""), key=f"prompt_{sc['id']}", height=80,
                    placeholder="e.g. The old fisherman waves and walks toward his boat, "
                    "waves roll onto the shore",
                    help="Describe who does what, in one or two short sentences. "
                    "Left empty, the scene's narration is used.",
                )
            c3.button("↑", key=f"up_{sc['id']}", on_click=move, args=(i, -1), disabled=i == 0)
            c3.button("↓", key=f"down_{sc['id']}", on_click=move, args=(i, 1),
                      disabled=i == len(ss.scenes) - 1)
            c3.button("✕", key=f"rm_{sc['id']}", on_click=remove, args=(i,))

    total_words = sum(len(s["text"].split()) for s in ss.scenes)
    n_ai = sum(1 for s in ss.scenes if s.get("effect") == "ai_video") if token else 0
    ai_note = f" {n_ai} AI-animated scenes, about ${n_ai * 0.05:.2f}." if n_ai else ""
    st.info(
        f"{len(ss.scenes)} scenes, about {fmt_minutes(total_words / WORDS_PER_SECOND)} long."
        f"{ai_note} A 10 minute video takes roughly 10 to 20 minutes to make."
    )

    # ---------- 4. Generate ----------
    st.subheader("4. Make the video")
    title = st.text_input("File name", value="my_video")
    if st.button("Generate video", type="primary"):
        settings = VideoSettings(
            format=fmt,
            quality=quality,
            voice=VOICES[voice_label],
            voice_rate=rate_str,
            captions=captions,
            image_mode=image_mode,
            music=music_path,
            music_volume=music_volume,
        )
        safe = "".join(c for c in title if c.isalnum() or c in "-_ ").strip() or "video"
        out = OUTPUT / f"{safe}_{time.strftime('%Y%m%d_%H%M%S')}.mp4"
        st.warning(
            "Working on it. Leave this page alone until it finishes: clicking or "
            "changing anything here stops the video. Progress also shows in the terminal."
        )
        bar = st.progress(0.0, text="Starting...")
        started = time.monotonic()

        def report(stage, f):
            if "failed" in stage or "could not" in stage:
                warnings.append(stage)
            elapsed = fmt_minutes(time.monotonic() - started)
            print(f"[{elapsed}] {stage}", flush=True)
            bar.progress(min(max(f, 0.0), 1.0), text=f"{stage}  (running {elapsed})")

        scenes = [
            Scene(image=Path(s["image"]), text=s["text"],
                  effect=s.get("effect", "pan_zoom"), motion_prompt=s.get("prompt", ""))
            for s in ss.scenes
        ]
        animator = ReplicateAnimator(token, settings.ai_model) if token and n_ai else None
        warnings = []
        try:
            make_video(
                [s.image for s in scenes], "", out, settings, scenes=scenes,
                progress=report,
                cache_dir=ROOT / "cache",
                animator=animator,
            )
            ss.last_video = out
            for w in warnings:
                st.warning(w)
        except Exception as exc:
            bar.empty()
            st.error(f"The video could not be made.\n\n{exc}")

    if ss.last_video and Path(ss.last_video).exists():
        st.success(f"Saved to {ss.last_video}")
        st.video(str(ss.last_video))
        with open(ss.last_video, "rb") as f:
            st.download_button("Download MP4", f, file_name=Path(ss.last_video).name, mime="video/mp4")
