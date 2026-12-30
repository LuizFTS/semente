"""Drive the desktop bridge the way the app does: JSON lines in, events out."""

import json
import queue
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
def analyzed(client, sample_video, tmp_path):
    client.send("analyze", source=str(sample_video), output_dir=str(tmp_path / "out"), settings=SETTINGS)
    data = client.wait("analyzed")["data"]
    client.wait("done")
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
    client.send("analyze", source=str(sample_video), output_dir=str(tmp_path / "o"), settings={**SETTINGS, "backend": "openai"})
    assert "servidor desligado" in client.wait("notice")["message"]
    assert client.wait("analyzed")["data"]["proposals"]


def test_cancel_only_frees_the_ui_when_the_job_stops(client, monkeypatch):
    monkeypatch.setattr(client.server, "_handle_analyze", lambda *_: client.server._cancellable(lambda: time.sleep(5)))
    job = client.send("analyze", source="x")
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
    client.send("analyze", source=str(sample_video), output_dir=str(tmp_path / "o"), settings={**SETTINGS, "min_score": 10})
    data = client.wait("analyzed")["data"]
    assert data["proposals"] == [] and data["others"]
    clip = data["others"][0]
    client.ask("save_work", project=data["project"], clips=[clip], others=[], plans={})
    client.send("open_project", project=data["project"])
    again = client.wait("analyzed")["data"]
    assert again["others"] == [] and again["proposals"][0]["criteria"] == clip["criteria"]
