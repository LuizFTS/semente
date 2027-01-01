"""Drive the desktop bridge the way the app does: JSON lines in, events out."""

import json
import queue
import shutil
import time
from pathlib import Path

import pytest

from engine.core.projects import merge_clips
from engine.interfaces import bridge as bridge_module
from engine.interfaces.bridge import BridgeServer, slugify, unique_path


class Client:
    def __init__(self):
        self.events = queue.Queue()
        self.server = BridgeServer(self)
        self.count = 0

    def write(self, line):
        self.events.put(json.loads(line))

    def flush(self):
        pass

    def send(self, cmd, **data):
        self.count += 1
        self.server.handle_command(json.dumps({"id": f"r{self.count}", "cmd": cmd, **data}))
        return f"r{self.count}"

    def wait(self, kind, req_id=None, timeout=40):
        seen, limit = [], time.monotonic() + timeout
        while time.monotonic() < limit:
            try:
                event = self.events.get(timeout=0.5)
            except queue.Empty:
                continue
            seen.append(event)
            if event["type"] == kind and req_id in (None, event.get("id")):
                return event
            assert event["type"] != "error", event
        raise AssertionError(f"no {kind!r}; got {[e['type'] for e in seen]}")

    def ask(self, cmd, **data):
        event = self.wait("result", self.send(cmd, **data))
        if "error" in event:
            raise RuntimeError(event["error"])
        return event["data"]

    def analyze(self, source, output_dir, settings, **extra):
        """Queue an analysis, wait for it and open its project."""
        self.ask("enqueue", source=str(source), output_dir=str(output_dir), settings=settings, **extra)
        ready = self.wait("project_ready")["data"]
        self.send("open_project", project=ready["project"])
        return self.wait("analyzed")["data"]


SETTINGS = {
    "min_score": 0,
    "backend": "none",
    "min_seconds": 1,
    "max_seconds": 4,
    "width": 270,
    "height": 480,
    "crop": "center",
    "video_encoder": "libx264",
}


@pytest.fixture
def client(tmp_path, monkeypatch, segments):
    monkeypatch.setenv("SEMENTE_PREVIEW_DIR", str(tmp_path / "preview"))
    monkeypatch.setattr(
        "engine.media.transcribe.transcribe",
        lambda *_, **__: {"text": segments[0]["text"], "language": "pt", "segments": json.loads(json.dumps(segments))},
    )
    c = Client()
    yield c
    c.server.close()


@pytest.fixture
def sample_video(sample_video, tmp_path):
    """Analyzing a local file moves it into the project: each test gets its own copy."""
    return Path(shutil.copy2(sample_video, tmp_path / "pregacao.mp4"))


@pytest.fixture
def analyzed(client, sample_video, tmp_path):
    data = client.analyze(sample_video, tmp_path / "out", SETTINGS)
    return data


def test_full_flow_from_analysis_to_video(client, analyzed, tmp_path):
    clip = {**analyzed["proposals"][0], "title": "Você tem fé?"}
    plan = client.ask("plan_clip", clip=clip, settings=SETTINGS)["plan"]
    ass = client.ask("plan_ass", plan=plan, settings=SETTINGS)
    assert "VOCÊ" in ass["ass"] and (tmp_path / "preview" / ass["font"]).is_file()
    assert len(client.ask("waveform", start=0, end=4, buckets=50)["peaks"]) == 50
    frame = client.ask("plan_frame", plan=plan, t=plan["cuts"][0]["start"] + 0.3, settings=SETTINGS)
    assert (tmp_path / "preview" / frame["file"]).is_file()

    for expected in ("voce-tem-fe.mp4", "voce-tem-fe-2.mp4"):  # never overwrites
        client.send("render", items=[{"clip": clip, "plan": plan}], output_dir=str(tmp_path / "out"), settings=SETTINGS)
        path = Path(client.wait("rendered")["data"]["paths"][0])
        client.wait("done")
        assert path.name == expected and path.is_file() and path.with_suffix(".json").is_file()


def test_work_is_saved_and_reopened(client, analyzed):
    clip = analyzed["proposals"][0]
    plan = client.ask("plan_clip", clip=clip, settings=SETTINGS)["plan"]
    plan.update(cuts=[{"start": 0.6, "end": 2.0}], edited=True)
    client.ask("save_work", project=analyzed["project"], clips=[{**clip, "title": "Novo"}], plans={clip["id"]: plan})
    assert client.ask("save_work", project="outro", clips=[]) == {"saved": False}

    other = Client()
    try:
        assert [p["id"] for p in other.ask("list_projects")["projects"]] == [analyzed["project"]]
        other.send("open_project", project=analyzed["project"])
        data = other.wait("analyzed")["data"]
        assert data["opened"] and data["proposals"][0]["title"] == "Novo"
        assert data["plans"][clip["id"]]["cuts"] == [{"start": 0.6, "end": 2.0}]
        with pytest.raises(RuntimeError, match="aberto"):
            other.ask("delete_project", project=analyzed["project"])
        with pytest.raises(RuntimeError, match="inválido"):
            other.ask("open_project", project="../fora")
    finally:
        other.server.close()
    assert client.ask("save_settings", settings=SETTINGS) == {}


def test_transcript_fix_reaches_untouched_captions_only(client, analyzed):
    clip = analyzed["proposals"][0]
    plan = client.ask("plan_clip", clip=clip, settings=SETTINGS)["plan"]
    client.send("update_transcript", edits=[{"index": 0, "text": "Vocês tem fé? Então ande."}])
    data = client.wait("transcript_updated")["data"]
    assert data["plans"][clip["id"]]["captions"][0]["words"][0]["text"] == "Vocês"
    plan["captions_edited"] = True
    client.ask("save_work", project=analyzed["project"], plans={clip["id"]: plan})
    client.send("update_transcript", edits=[{"index": 0, "text": "Nós tem fé? Então ande."}])
    assert client.wait("transcript_updated")["data"]["plans"] == {}


def test_edit_helpers(client, analyzed):
    plan = client.ask("plan_clip", clip={**analyzed["proposals"][0], "start": 0.5, "end": 4.0, "exact": True}, settings=SETTINGS)["plan"]
    pauses = client.ask("plan_pauses", plan=plan)
    assert pauses["removed"] == 1 and len(pauses["cuts"]) == 2
    assert client.ask("plan_regroup", plan=plan, max_words=1)["captions_max_words"] == 1
    words = [{"t0": 0, "t1": 1, "text": "a"}, {"t0": 1, "t1": 2, "text": "b"}]
    fixed = client.ask("retime_block", words=words, text="a novo b")["words"]
    assert [w["text"] for w in fixed] == ["a", "novo", "b"] and fixed[-1] == {"t0": 1, "t1": 2, "text": "b"}


def test_settings_are_stored_as_differences(client, monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "segredo")
    current = client.ask("get_settings")
    client.ask("save_settings", settings={**current, "backend": "openai", "openai_base_url": "http://localhost:1/v1"})
    stored = (tmp_path / "data" / "settings.json").read_text(encoding="utf-8")
    assert "segredo" not in stored and json.loads(stored).keys() == {"backend", "openai_base_url"}
    assert client.ask("get_settings")["backend"] == "openai"
    assert client.ask("reset_settings")["backend"] == current["backend"]


def test_ai_failure_falls_back_to_offline_picker(client, sample_video, tmp_path, monkeypatch):
    def offline(*_, **__):
        raise ConnectionError("servidor desligado")

    monkeypatch.setattr("engine.ai.llm.make_backend", offline)
    client.ask("enqueue", source=str(sample_video), output_dir=str(tmp_path / "o"), settings={**SETTINGS, "backend": "openai"})
    assert "servidor desligado" in client.wait("notice")["message"]
    assert client.wait("project_ready")["data"]["clips"]


def test_cancel_only_frees_the_ui_when_the_job_stops(client, monkeypatch):
    server = client.server
    monkeypatch.setattr(server, "_handle_render", lambda *_: server._cancellable(lambda: time.sleep(5), server._check_cancel))
    job = client.send("render")
    client.send("cancel")
    started = time.monotonic()
    kinds = []
    while (event := client.events.get(timeout=5))["type"] != "done":
        kinds.append(event["type"])
    assert event["id"] == job and "error" in kinds and time.monotonic() - started < 2


def test_names():
    assert slugify("Você tem fé? / Mateus 6:33") == "voce-tem-fe-mateus-6-33"
    assert slugify("???") == "corte" and len(slugify("palavra " * 30)) <= 60


def test_unique_path(tmp_path):
    (tmp_path / "a.mp4").touch()
    assert unique_path(tmp_path, "a").name == "a-2.mp4"


def test_reanalysis_keeps_manual_work():
    old = [{"id": "1", "start": 0, "end": 9}, {"id": "2", "start": 20, "end": 30}, {"id": "3", "start": 50, "end": 60, "edited": True}]
    new = [{"id": "4", "start": 20.1, "end": 30}, {"id": "5", "start": 70, "end": 80}]
    assert [c["id"] for c in merge_clips(old, {"2": {"edited": True}}, new)] == ["2", "3", "5"]


def test_module_exposes_main():
    assert callable(bridge_module.main)


def test_clips_below_the_minimum_are_kept_apart_until_added(client, sample_video, tmp_path):
    data = client.analyze(sample_video, tmp_path / "o", {**SETTINGS, "min_score": 10})
    assert data["proposals"] == [] and data["others"]
    clip = data["others"][0]
    client.ask("save_work", project=data["project"], clips=[clip], others=[], plans={})
    client.send("open_project", project=data["project"])
    again = client.wait("analyzed")["data"]
    assert again["others"] == [] and again["proposals"][0]["criteria"] == clip["criteria"]


def _make_wav_bytes(seconds: float = 0.5, rate: int = 48000) -> bytes:
    import io
    import wave

    import numpy as np

    t = np.arange(int(rate * seconds)) / rate
    samples = (0.5 * np.sin(2 * np.pi * 440.0 * t) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(samples.tobytes())
    return buf.getvalue()


class _FakeLLM:
    name = "fake-llm"

    def close(self) -> None:
        pass

    def complete(self, prompt: str, task) -> str:
        return "{}"


class _FakeSpeaker:
    def __init__(self, seconds: float = 0.5, engine: str = "server", model: str = "fake", speak_fn=None):
        self.engine = engine
        self.model = model
        self._seconds = seconds
        self._speak_fn = speak_fn

    def speak(self, text: str, voice: str, language: str) -> bytes:
        if self._speak_fn is not None:
            return self._speak_fn(text, voice, language)
        return _make_wav_bytes(self._seconds)


def _patch_dub(monkeypatch, *, seconds: float = 0.5, speak_fn=None):
    speaker = _FakeSpeaker(seconds=seconds, speak_fn=speak_fn)
    monkeypatch.setattr("engine.ai.llm.make_backend", lambda *_, **__: _FakeLLM())
    monkeypatch.setattr("engine.edit.localize.make_backend", lambda *_, **__: _FakeLLM())
    monkeypatch.setattr(
        "engine.edit.localize.translate_lines",
        lambda backend, lines, language, log=print: ["Deus é bom." for _ in lines],
    )
    monkeypatch.setattr(
        "engine.edit.localize.shorten_lines",
        lambda backend, lines, language, log=print: ["" for _ in lines],
    )
    monkeypatch.setattr(
        "engine.edit.localize.translate_post",
        lambda backend, title, desc, tags, language, log=print: ("Título Traduzido", "Descrição traduzida", ["#fe", "#paz"]),
    )
    monkeypatch.setattr("engine.media.tts.make_speaker", lambda *_, **__: speaker)
    monkeypatch.setattr("engine.edit.localize.make_speaker", lambda *_, **__: speaker)
    monkeypatch.setattr("engine.edit.localize.default_voice", lambda *_, **__: "VozTeste")
    monkeypatch.setattr("engine.media.tts.default_voice", lambda *_, **__: "VozTeste")
    from engine.edit.plan import CaptionWord

    def _time_words(sents, *_):
        for s in sents:
            words = s.text.split() or ["..."]
            step = max(0.05, s.duration / len(words))
            s.words = [CaptionWord(round(i * step, 3), round((i + 1) * step, 3), w) for i, w in enumerate(words)]

    monkeypatch.setattr("engine.edit.localize.time_words", _time_words)
    return speaker


def _dub_settings(**overrides):
    return {**SETTINGS, "backend": "gemini", "tts_backend": "server", "tts_voice": "VozTeste", **overrides}


def _with_translation(plan: dict, *, language: str = "es", captions: bool = True, audio: bool = True) -> dict:
    return {
        **plan,
        "translation": {
            "language": language,
            "captions": captions,
            "audio": audio,
            "engine": "",
            "voice": "",
            "original_db": None,
            "title": "",
            "description": "",
            "hashtags": [],
            "sentences": [],
        },
    }


def _drain_until_done(client: Client, job_id: str, timeout: float = 40) -> list[dict]:
    events, limit = [], time.monotonic() + timeout
    while time.monotonic() < limit:
        try:
            event = client.events.get(timeout=0.5)
        except queue.Empty:
            continue
        events.append(event)
        if event["type"] == "done" and event.get("id") == job_id:
            return events
    raise AssertionError(f"job {job_id} did not finish; got {[e['type'] for e in events]}")


def test_translate_preview_and_reopen(client, analyzed, monkeypatch, tmp_path):
    _patch_dub(monkeypatch, seconds=0.5)
    clip = analyzed["proposals"][0]
    plan = _with_translation(client.ask("plan_clip", clip=clip, settings=SETTINGS)["plan"])

    job = client.send("translate", items=[{"clip": clip, "plan": plan}], settings=_dub_settings())
    events = _drain_until_done(client, job)
    assert not any(e["type"] == "error" for e in events), events
    assert any(e["type"] == "progress" and e["stage"] == "translate" for e in events)
    translated_events = [e for e in events if e["type"] == "translated"]
    assert translated_events
    last_tr = translated_events[-1]["data"]
    assert last_tr["clip_id"] == clip["id"]
    assert last_tr["translation"]["sentences"][0]["text"] == "Deus é bom."

    plan["translation"] = last_tr["translation"]
    dub = client.ask("plan_dub", plan=plan, settings=_dub_settings())
    assert dub["sentences"]
    assert dub["file"] and (tmp_path / "preview" / dub["file"]).is_file()
    sid = dub["sentences"][0]["id"]
    assert dub["states"][sid]["state"] == "ready"
    assert dub["states"][sid]["flag"] == ""

    ass = client.ask("plan_ass", plan=plan, settings=_dub_settings())
    assert "DEUS" in ass["ass"]

    proof = client.ask("plan_proof", plan=plan, settings=_dub_settings())
    assert (tmp_path / "preview" / proof["file"]).is_file()

    # Reopening keeps the translation.
    other = Client()
    try:
        other.send("open_project", project=analyzed["project"])
        reopened = other.wait("analyzed")["data"]
        assert reopened["plans"][clip["id"]]["translation"]["sentences"][0]["text"] == "Deus é bom."
    finally:
        other.server.close()


def test_render_completes_translation_and_uses_translated_metadata(client, analyzed, monkeypatch, tmp_path):
    _patch_dub(monkeypatch, seconds=0.5)
    clip = {**analyzed["proposals"][0], "title": "Original Title"}
    plan = _with_translation(client.ask("plan_clip", clip=clip, settings=SETTINGS)["plan"])

    job = client.send("render", items=[{"clip": clip, "plan": plan}], output_dir=str(tmp_path / "out"), settings=_dub_settings())
    events = _drain_until_done(client, job)
    assert not any(e["type"] == "error" for e in events), events
    assert any(e["type"] == "translated" for e in events)
    assert any(e["type"] == "progress" and e["stage"] == "translate" for e in events)
    rendered_ev = next(e for e in events if e["type"] == "rendered")
    video_path = Path(rendered_ev["data"]["paths"][0])
    assert video_path.name == "titulo-traduzido.mp4"
    meta = json.loads(video_path.with_suffix(".json").read_text(encoding="utf-8"))
    assert meta["title"] == "Título Traduzido"
    assert meta["description"] == "Descrição traduzida"
    assert meta["hashtags"] == ["#fe", "#paz"]


def test_render_partial_failure_overflow_renders_other_and_reports_error(client, analyzed, monkeypatch, tmp_path):
    good_clip = {**analyzed["proposals"][0], "id": "good-1", "title": "Corte Bom"}
    bad_clip = {**analyzed["proposals"][0], "id": "bad-1", "title": "Corte Longo"}
    good_plan = _with_translation(client.ask("plan_clip", clip=good_clip, settings=SETTINGS)["plan"])
    bad_plan = _with_translation(client.ask("plan_clip", clip=bad_clip, settings=SETTINGS)["plan"])

    # Make the bad clip's sentence overflow even after shortening.
    def _speak(text: str, voice: str, language: str) -> bytes:
        return _make_wav_bytes(10.0 if "OVERFLOW" in text else 0.5)

    def _translate(backend, lines, language, log=print):
        return ["OVERFLOW " + line.source for line in lines]

    _patch_dub(monkeypatch, speak_fn=_speak)
    monkeypatch.setattr("engine.edit.localize.translate_lines", _translate)
    monkeypatch.setattr("engine.edit.localize.shorten_lines", lambda b, lines, lang, log=print: ["" for _ in lines])
    monkeypatch.setattr(
        "engine.edit.localize.translate_post",
        lambda b, title, desc, tags, lang, log=print: (title, desc, tags),
    )

    # Actually make the good clip use a non-overflow sentence by setting its text upfront.
    from engine.edit.plan import EditPlan
    from engine.edit.sentences import sync_sentences

    gs = sync_sentences(EditPlan.from_dict(good_plan))
    good_plan["translation"]["sentences"] = [
        {
            "id": s.id,
            "start": s.start,
            "end": s.end,
            "source": s.source,
            "text": "Bom dia.",
            "translated_from": s.source,
            "edited": False,
            "shortened": 0,
            "audio": "",
            "duration": 0.0,
            "words": [],
        }
        for s in gs
    ]

    job = client.send(
        "render",
        items=[{"clip": bad_clip, "plan": bad_plan}, {"clip": good_clip, "plan": good_plan}],
        output_dir=str(tmp_path / "out"),
        settings=_dub_settings(),
    )
    events = _drain_until_done(client, job)
    rendered_ev = [e for e in events if e["type"] == "rendered"]
    assert rendered_ev and len(rendered_ev[0]["data"]["paths"]) == 1
    assert Path(rendered_ev[0]["data"]["paths"][0]).name == "corte-bom.mp4"
    errors = [e for e in events if e["type"] == "error"]
    assert errors and "Corte Longo" in errors[0]["message"]
    assert not any(e["type"] == "status" and e["message"] == "Renderização concluída!" for e in events)

    # In the editor the same clip only gives a warning; alone in a render, nothing is announced as ready.
    job = client.send("translate", items=[{"clip": bad_clip, "plan": bad_plan}], settings=_dub_settings())
    events = _drain_until_done(client, job)
    assert not any(e["type"] == "error" for e in events)
    assert any(e["type"] == "notice" and "Corte Longo" in e["message"] for e in events)
    job = client.send(
        "render",
        items=[{"clip": bad_clip, "plan": bad_plan}],
        output_dir=str(tmp_path / "out"),
        settings=_dub_settings(),
    )
    events = _drain_until_done(client, job)
    assert any(e["type"] == "error" for e in events) and not any(e["type"] == "rendered" for e in events)


def test_moviepy_refuses_active_translation(client, analyzed, tmp_path):
    clip = analyzed["proposals"][0]
    plan = _with_translation(client.ask("plan_clip", clip=clip, settings=SETTINGS)["plan"])
    job = client.send(
        "render",
        items=[{"clip": clip, "plan": plan}],
        output_dir=str(tmp_path / "out"),
        settings={**SETTINGS, "render_engine": "moviepy"},
    )
    events = _drain_until_done(client, job)
    errors = [e for e in events if e["type"] == "error"]
    assert errors
    assert errors[0]["message"] == "O motor MoviePy não faz tradução nem dublagem. Use o FFmpeg em Configurações."


def test_result_goes_to_its_own_project(client, analyzed, monkeypatch, tmp_path):
    entered = queue.Queue()
    release = queue.Queue()

    def _blocking_speak(text: str, voice: str, language: str) -> bytes:
        entered.put(True)
        release.get(timeout=10)
        return _make_wav_bytes(0.5)

    _patch_dub(monkeypatch, speak_fn=_blocking_speak)
    clip = analyzed["proposals"][0]
    plan = _with_translation(client.ask("plan_clip", clip=clip, settings=SETTINGS)["plan"])
    # Save a cut edit later to verify only translation is replaced.
    plan["cuts"] = [{"start": 0.5, "end": 3.5}]
    client.ask("save_work", project=analyzed["project"], plans={clip["id"]: plan})

    # Create a second project on disk.
    second_id = "second-project"
    second_project = {
        "id": second_id,
        "source": analyzed["source"],
        "duration": analyzed["duration"],
        "transcript_file": "",
        "clips": [{"id": "c2", "start": 0, "end": 2, "title": "Second"}],
        "others": [],
        "plans": {},
    }
    client.server._store.save(second_project, {"text": "oi", "language": "pt", "segments": []})

    job = client.send("translate", items=[{"clip": clip, "plan": plan}], settings=_dub_settings())
    assert entered.get(timeout=10) is True

    # Opening another project while busy is refused.
    with pytest.raises(RuntimeError, match="Aguarde a tarefa atual"):
        client.ask("open_project", project=second_id)

    # Even if _project is forcibly swapped, the result goes to the original project only.
    with client.server._state:
        client.server._project = second_project
    release.put(True)
    events = _drain_until_done(client, job)
    assert not any(e["type"] == "error" for e in events), events

    reloaded_first, _ = client.server._store.load(analyzed["project"])
    reloaded_second, _ = client.server._store.load(second_id)
    assert reloaded_first["plans"][clip["id"]]["translation"]["sentences"][0]["text"] == "Deus é bom."
    assert reloaded_first["plans"][clip["id"]]["cuts"] == [{"start": 0.5, "end": 3.5}]
    assert reloaded_second["plans"] == {}


def test_open_project_cleans_unreferenced_dub_files(client, analyzed):
    pid = analyzed["project"]
    dub_dir = client.server._store.dub_dir(pid)
    dub_dir.mkdir(parents=True, exist_ok=True)
    used = dub_dir / "keep.wav"
    unused = dub_dir / "orphan.wav"
    used.write_bytes(b"RIFF")
    unused.write_bytes(b"RIFF")
    sub = dub_dir / "subdir"
    sub.mkdir()
    (sub / "nested.wav").write_bytes(b"RIFF")

    clip = analyzed["proposals"][0]
    plan = _with_translation(client.ask("plan_clip", clip=clip, settings=SETTINGS)["plan"])
    plan["translation"]["sentences"] = [
        {"id": "s0", "start": 0.0, "end": 1.0, "source": "a", "text": "b", "translated_from": "a", "audio": "keep.wav", "duration": 0.5, "words": []}
    ]
    client.ask("save_work", project=pid, plans={clip["id"]: plan})

    other = Client()
    try:
        other.send("open_project", project=pid)
        other.wait("analyzed")
    finally:
        other.server.close()

    assert used.is_file()
    assert not unused.exists()
    assert (sub / "nested.wav").is_file()


def test_test_voice_and_list_voices_and_plan_dub_edge_cases(client, analyzed):
    # test_voice with nothing listening returns ok: False and a readable message.
    res = client.ask(
        "test_voice",
        settings={**SETTINGS, "tts_backend": "server", "tts_base_url": "http://127.0.0.1:1/v1", "tts_voice": "v"},
        language="pt-BR",
        engine="server",
        voice="v",
    )
    assert res["ok"] is False
    assert res["file"] == ""
    assert res["message"]

    # plan_dub on a plan without translation returns empty values.
    clip = analyzed["proposals"][0]
    plain_plan = client.ask("plan_clip", clip=clip, settings=SETTINGS)["plan"]
    assert client.ask("plan_dub", plan=plain_plan, settings=SETTINGS) == {"sentences": [], "states": {}, "file": ""}

    # plan_dub treats missing audio files as no audio instead of failing.
    tr_plan = _with_translation(plain_plan)
    tr_plan["translation"]["sentences"] = [
        {
            "id": "s0",
            "start": tr_plan["cuts"][0]["start"],
            "end": tr_plan["cuts"][0]["end"],
            "source": "x",
            "text": "Olá",
            "translated_from": "x",
            "audio": "gone.wav",
            "duration": 1.0,
            "words": [{"t0": 0.0, "t1": 1.0, "text": "Olá"}],
        }
    ]
    dub = client.ask("plan_dub", plan=tr_plan, settings=SETTINGS)
    assert dub["file"] == ""
    assert dub["sentences"][0]["audio"] == ""
    assert dub["sentences"][0]["duration"] == 0
    assert dub["sentences"][0]["words"] == []
    sid = dub["sentences"][0]["id"]
    assert dub["states"][sid]["speed"] == 1.0
    assert dub["states"][sid]["flag"] == ""


def test_list_voices_and_test_voice_success(client, monkeypatch, tmp_path):
    _patch_dub(monkeypatch, seconds=0.4)
    monkeypatch.setattr("engine.media.tts.list_voices", lambda *_, **__: [{"id": "V1", "label": "Voz 1"}])
    assert client.ask("list_voices", settings=_dub_settings(), language="es", engine="server") == {
        "voices": [{"id": "V1", "label": "Voz 1"}]
    }
    res = client.ask("test_voice", settings=_dub_settings(), language="fr", engine="server", voice="")
    assert res["ok"] is True
    assert res["file"].startswith("view-") and res["file"].endswith(".wav")
    assert (tmp_path / "preview" / res["file"]).is_file()


def test_a_rendered_clip_is_ready_to_publish(client, analyzed, tmp_path):
    clip = {**analyzed["proposals"][0], "title": "Fé", "hashtags": ["#fe"]}
    plan = client.ask("plan_clip", clip=clip, settings=SETTINGS)["plan"]
    for _ in range(2):  # the second render takes the place of the first
        client.send("render", items=[{"clip": clip, "plan": plan}], output_dir=str(tmp_path / "out"), settings=SETTINGS)
        path = client.wait("rendered")["data"]["paths"][0]
        client.wait("done")
    [post] = client.ask("publish")["posts"]
    assert (post["title"], post["hashtags"], post["file"]) == ("Fé", ["#fe"], path)
    assert post["dubbed"] is False and post["synthetic"] is False and post["state"] == "draft"
    with pytest.raises(RuntimeError, match="canal"):
        client.ask("publish_send", ids=[post["id"]])
