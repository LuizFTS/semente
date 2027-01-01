"""The queue: a video is fetched while another one is transcribed, and the editor stays free."""

import json
import shutil
import threading
from pathlib import Path

import pytest
from test_bridge import SETTINGS, Client


@pytest.fixture
def gate(monkeypatch, segments):
    """Fake transcriber that only finishes when told to."""
    gate = {"open": threading.Event(), "running": 0, "most": 0}
    lock = threading.Lock()

    def transcribe(*_, cancel_event=None, **__):
        with lock:
            gate["running"] += 1
            gate["most"] = max(gate["most"], gate["running"])
        try:
            while not gate["open"].wait(0.02):
                if cancel_event.is_set():
                    raise RuntimeError("cancelado")
        finally:
            with lock:
                gate["running"] -= 1
        return {"text": "x", "language": "pt", "segments": json.loads(json.dumps(segments))}

    monkeypatch.setattr("engine.media.transcribe.transcribe", transcribe)
    yield gate
    gate["open"].set()


@pytest.fixture
def client(tmp_path, monkeypatch, gate):
    monkeypatch.setenv("SEMENTE_PREVIEW_DIR", str(tmp_path / "preview"))
    c = Client()
    yield c
    c.server.close()


@pytest.fixture
def videos(sample_video, tmp_path):
    return [Path(shutil.copy2(sample_video, tmp_path / f"{name}.mp4")) for name in ("um", "dois", "tres")]


def add(client, source, tmp_path):
    return client.ask("enqueue", source=str(source), output_dir=str(tmp_path / "out"), settings=SETTINGS)


def states(client, *wanted):
    while [i["state"] for i in client.wait("queue")["items"]] != list(wanted):
        pass


def test_others_are_fetched_while_one_is_transcribed(client, videos, tmp_path, gate):
    for v in videos:
        add(client, v, tmp_path)
    assert [i["title"] for i in client.ask("queue")["items"]] == ["um", "dois", "tres"]
    client.server._emit_queue()
    states(client, "analyzing", "fetched", "fetched")
    assert not any(v.exists() for v in videos)  # all three already inside their projects
    gate["open"].set()
    assert [client.wait("project_ready")["data"]["title"] for _ in videos] == ["um", "dois", "tres"]
    assert gate["most"] == 1
    assert {p["stage"] for p in client.ask("list_projects")["projects"]} == {"ready"}


def test_the_open_project_can_be_edited_and_rendered_meanwhile(client, videos, tmp_path, gate):
    gate["open"].set()
    first = client.analyze(videos[0], tmp_path / "out", SETTINGS)
    gate["open"].clear()
    add(client, videos[1], tmp_path)
    states(client, "analyzing")
    clip = first["proposals"][0]
    plan = client.ask("plan_clip", clip=clip, settings=SETTINGS)["plan"]
    client.send("render", items=[{"clip": clip, "plan": plan}], output_dir=str(tmp_path / "out"), settings=SETTINGS)
    assert Path(client.wait("rendered")["data"]["paths"][0]).is_file()
    client.wait("done")
    client.send("open_project", project=first["project"])
    client.wait("analyzed")
    gate["open"].set()
    ready = client.wait("project_ready")["data"]
    assert ready["open"] is False and client.server._project["id"] == first["project"]  # nobody is interrupted


def test_cancelling_one_lets_the_others_go_on(client, videos, tmp_path, gate):
    ids = [add(client, v, tmp_path)["id"] for v in videos]
    client.server._emit_queue()
    states(client, "analyzing", "fetched", "fetched")
    client.ask("queue_remove", item=ids[1])
    client.ask("queue_remove", item=ids[0])
    states(client, "analyzing")
    gate["open"].set()
    assert client.wait("project_ready")["data"]["title"] == "tres"
    stages = {p["title"]: p["stage"] for p in client.ask("list_projects")["projects"]}
    assert stages == {"um": "transcribe", "dois": "transcribe", "tres": "ready"}  # ready to continue


def test_a_failure_waits_for_a_new_try_without_stopping_the_queue(client, videos, tmp_path, gate, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr("engine.media.align.ensure_aligned", lambda *_: 1 / 0)
        gate["open"].set()
        failed = add(client, videos[0], tmp_path)
        states(client, "error")
    add(client, videos[1], tmp_path)
    assert client.wait("project_ready")["data"]["title"] == "dois"
    client.ask("queue_retry", item=failed["id"])
    assert client.wait("project_ready")["data"]["project"] == failed["project"]


def test_the_same_video_is_not_queued_twice_nor_deleted_while_queued(client, videos, tmp_path):
    first = add(client, videos[0], tmp_path)
    states(client, "analyzing")
    with pytest.raises(RuntimeError, match="já está na fila"):
        add(client, videos[0], tmp_path)
    with pytest.raises(RuntimeError, match="está na fila"):
        client.ask("delete_project", project=first["project"])


def test_edits_made_during_a_new_analysis_of_the_same_project_survive(client, videos, tmp_path, gate):
    gate["open"].set()
    first = client.analyze(videos[0], tmp_path / "out", SETTINGS)
    gate["open"].clear()
    add(client, videos[0], tmp_path)
    states(client, "analyzing")
    clip = {**first["proposals"][0], "title": "Editado", "edited": True}
    client.ask("save_work", project=first["project"], clips=[clip], plans={})
    gate["open"].set()
    again = client.wait("analyzed")["data"]
    assert again["proposals"][0]["title"] == "Editado"
    assert client.wait("project_ready")["data"]["open"] is True


def test_a_project_gets_a_name_even_while_it_is_in_the_queue(client, videos, tmp_path, gate):
    pid = add(client, videos[0], tmp_path)["project"]
    states(client, "analyzing")
    client.ask("rename_project", project=pid, name="  Culto de  domingo ")
    assert client.ask("queue")["items"][0]["title"] == "Culto de domingo"
    gate["open"].set()
    assert client.wait("project_ready")["data"]["title"] == "Culto de domingo"
    client.send("open_project", project=pid)
    assert client.wait("analyzed")["data"]["title"] == "Culto de domingo"
    assert client.ask("rename_project", project=pid, name="Outro")["projects"][0]["title"] == "Outro"
    client.ask("save_work", project=pid, clips=[], plans={})  # the autosave keeps it
    assert client.ask("list_projects")["projects"][0]["title"] == "Outro"
    assert client.ask("rename_project", project=pid, name=" ")["projects"][0]["title"] == "um"
