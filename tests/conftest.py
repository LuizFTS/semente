import os
import shutil
import subprocess

import pytest

# Whatever the developer configured in .env or in the shell must not change the results.
_CONFIG = (
    "CEREBRO_",
    "GEMINI_",
    "GOOGLE_API_KEY",
    "OPENAI_",
    "ANTHROPIC_",
    "WHISPER_",
    "USE_WHISPER_API",
    "SUBTITLE_",
    "VIDEO_",
    "TTS_",
    "TRANSLATE_",
)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """Tests never touch the user's real projects, settings and cache (using it also expires old files)."""
    monkeypatch.setattr("engine.core.config._load_dotenv", lambda: None)
    for name in list(os.environ):
        if name.startswith(_CONFIG):
            monkeypatch.delenv(name)
    monkeypatch.setenv("SEMENTE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SEMENTE_CACHE_DIR", str(tmp_path / "cache"))


@pytest.fixture(scope="session")
def sample_video(tmp_path_factory):
    """6 s of 640x360 video at 25 fps: left half red, right half blue. A tone with a pause from 1.7 to 2.9 s."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("needs ffmpeg")
    path = tmp_path_factory.mktemp("media") / "sample.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y"]
        + ["-f", "lavfi", "-i", "color=red:s=320x360:r=25:d=6", "-f", "lavfi", "-i", "color=blue:s=320x360:r=25:d=6"]
        + ["-f", "lavfi", "-i", "sine=440:d=6:r=44100", "-filter_complex", "[0:v][1:v]hstack[v];[2:a]volume=0:enable='between(t,1.7,2.9)'[a]"]
        + ["-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
        + ["-c:a", "aac", "-shortest", str(path)],
        check=True,
    )
    return path


@pytest.fixture
def segments():
    words = [("Você", 0.5, 0.9), ("tem", 0.9, 1.2), ("fé?", 1.2, 1.6), ("Então", 3.0, 3.4), ("ande.", 3.4, 4.0)]
    return [
        {
            "start": 0.5,
            "end": 4.0,
            "text": " ".join(w for w, _, _ in words),
            "words": [{"word": w, "start": a, "end": b} for w, a, b in words],
        }
    ]
