"""Projects that hold everything: video, transcript, suggestions and edits, from the first moment."""

import json
import os
import shutil
import time
import zipfile
from pathlib import Path

import pytest
from test_bridge import SETTINGS as BASE
from test_bridge import Client

from engine.core import projects as projects_module
from engine.core.package import export_project, import_project
from engine.core.projects import ProjectStore, source_key

# The engine ``heard`` replaces. The default one depends on what is installed, and the CI has no faster-whisper.
SETTINGS = {**BASE, "use_whisper_api": False, "whisper_engine": "faster-whisper"}


@pytest.fixture
def heard(monkeypatch, segments):
    """Fake transcriber; counts how many times it ran."""
    calls = []

    def transcribe(*_, **__):
        calls.append(1)
        return {"text": segments[0]["text"], "language": "pt", "segments": json.loads(json.dumps(segments))}

    monkeypatch.setattr("engine.media.transcribe._faster_whisper", transcribe)
    return calls


@pytest.fixture
def client(tmp_path, monkeypatch, heard):
    monkeypatch.setenv("SEMENTE_PREVIEW_DIR", str(tmp_path / "preview"))
    c = Client()
    yield c
    c.server.close()


@pytest.fixture
def video(sample_video, tmp_path):
    (tmp_path / "videos").mkdir()
    return Path(shutil.copy2(sample_video, tmp_path / "videos" / "pregacao.mp4"))


def analyze(client, source, tmp_path, **extra):
    settings = {**SETTINGS, **extra.pop("settings", {})}
    return client.analyze(source, tmp_path / "out", settings, **extra)


def queued(client, source, tmp_path, **settings):
    return client.ask("enqueue", source=str(source), output_dir=str(tmp_path), settings={**SETTINGS, **settings})


def wait_queue(client, until):
    """Queue event whose items satisfy ``until``."""
    while not until(items := client.wait("queue")["items"]):
        pass
    return items


def fails(client):
    return wait_queue(client, lambda items: any(i["state"] == "error" for i in items))[0]["message"]


def listed(client):
    return {p["id"]: p for p in client.ask("list_projects")["projects"]}


def test_a_local_video_is_moved_into_the_project_and_given_back_when_deleted(client, video, tmp_path):
    content = video.read_bytes()
    data = analyze(client, video, tmp_path)
    inside = Path(data["source"]["path"])
    assert not video.exists() and inside.read_bytes() == content
    assert inside.parent == tmp_path / "data" / "projects" / data["project"]

    other = Client()
    try:
        assert other.ask("delete_project", project=data["project"])["restored"] == str(video)
    finally:
        other.server.close()
    assert video.read_bytes() == content and not inside.parent.exists()


def test_giving_back_never_overwrites_another_file(client, video, tmp_path):
    data = analyze(client, video, tmp_path)
    video.write_bytes(b"outro arquivo")
    restored = Path(ProjectStore().delete(data["project"]))
    assert video.read_bytes() == b"outro arquivo" and restored != video and restored.is_file()


def test_something_that_is_not_a_video_stays_where_it_was(client, tmp_path):
    note = tmp_path / "anotacoes.txt"
    note.write_text("texto")
    with pytest.raises(RuntimeError, match="não é um vídeo"):
        queued(client, note, tmp_path)
    assert note.read_text() == "texto" and listed(client) == {}


def test_another_drive_copies_then_removes_and_a_busy_original_is_kept(tmp_path, monkeypatch):
    store = ProjectStore(tmp_path / "p")
    real = os.replace

    def other_drive(src, dst):
        if Path(src).parent != Path(dst).parent:
            raise OSError(18, "other drive")
        real(src, dst)

    monkeypatch.setattr(projects_module.os, "replace", other_drive)
    src = tmp_path / "a.mp4"
    src.write_bytes(b"v" * 1000)
    project = {"id": "x", "source": {"path": str(src), "id": "x", "original": str(src)}}
    store.put_video(project, src)
    assert not src.exists() and Path(project["source"]["path"]).read_bytes() == b"v" * 1000
    assert project["source"]["moved_from"] == str(src)

    src.write_bytes(b"w" * 10)
    unlink = Path.unlink

    def in_use(self, missing_ok=False):
        if self == src:
            raise PermissionError("em uso")
        unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", in_use)
    busy = {"id": "y", "source": {"path": str(src), "id": "y", "original": str(src)}}
    logs = []
    store.put_video(busy, src, log=lambda m, **_: logs.append(m))
    assert src.exists() and "moved_from" not in busy["source"] and "original" in logs[0]


def test_analyzing_again_uses_the_video_and_the_transcript_of_the_project(client, video, tmp_path, heard):
    first = analyze(client, video, tmp_path)
    old = time.time() - 30 * 86400
    for file in Path(first["source"]["path"]).parent.rglob("*"):
        os.utime(file, (old, old))  # a month later nothing has expired
    again = analyze(client, video, tmp_path)  # the path typed before no longer exists
    assert again["project"] == first["project"] and len(heard) == 1
    analyze(client, video, tmp_path, settings={"use_cache": False})
    assert len(heard) == 2


def test_two_periods_of_the_same_video_do_not_depend_on_each_other(client, video, tmp_path):
    whole = analyze(client, video, tmp_path)
    part = analyze(client, video, tmp_path, range={"start": "0:00", "end": "0:05"})
    assert whole["project"] != part["project"]
    ProjectStore().delete(whole["project"])
    assert Path(part["source"]["path"]).is_file() and video.is_file()


def test_a_cancelled_analysis_is_listed_and_continues(client, video, tmp_path, monkeypatch, heard):
    def cancelled(*_, **__):
        client.server._queue.remove(client.server._queue.to_list()[0]["id"])
        raise RuntimeError("parou")

    with monkeypatch.context() as m:
        m.setattr("engine.ai.llm.grade_clips", cancelled)
        client.send("enqueue", source=str(video), output_dir=str(tmp_path), settings=SETTINGS)
        wait_queue(client, lambda items: items and items[0]["state"] == "analyzing")
        wait_queue(client, lambda items: not items)
    (pid, entry), = listed(client).items()
    assert entry["stage"] == "clips" and entry["request"]["source"] == str(video) and entry["title"] == "pregacao"
    with pytest.raises(RuntimeError, match="Continuar"):
        client.ask("open_project", project=pid)
    data = analyze(client, entry["request"]["source"], tmp_path)
    assert data["project"] == pid and len(heard) == 1 and listed(client)[pid]["stage"] == "ready"


def test_a_failed_new_analysis_keeps_the_finished_project(client, video, tmp_path, monkeypatch):
    data = analyze(client, video, tmp_path)
    monkeypatch.setattr("engine.media.transcribe._faster_whisper", lambda *_, **__: {"text": "", "segments": []})
    queued(client, video, tmp_path, use_cache=False)
    fails(client)
    assert listed(client)[data["project"]]["stage"] == "ready"
    client.send("open_project", project=data["project"])
    assert client.wait("analyzed")["data"]["proposals"] == data["proposals"]


def test_a_download_goes_straight_to_the_project(client, sample_video, tmp_path, monkeypatch):
    yt_dlp = pytest.importorskip("yt_dlp")
    downloads = []

    class FakeYDL:
        def __init__(self, options):
            self.target = Path(options["outtmpl"].replace("%(ext)s", "mp4"))

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def extract_info(self, url, download):
            downloads.append(url)
            shutil.copy2(sample_video, self.target)
            return {"id": "abcdefghijk", "title": "Culto", "extractor_key": "Youtube", "requested_downloads": [{"filepath": str(self.target)}]}

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    data = analyze(client, "https://youtu.be/abcdefghijk?si=x", tmp_path)
    assert data["project"] == "youtube-abcdefghijk" and data["source"]["title"] == "Culto"
    assert Path(data["source"]["path"]).parent.name == data["project"]
    analyze(client, "https://www.youtube.com/watch?v=abcdefghijk&t=3", tmp_path)
    assert len(downloads) == 1
    assert ProjectStore().delete(data["project"]) == ""


def test_source_key_is_the_same_for_every_address_of_a_video():
    for url in ("https://youtu.be/abcdefghijk", "https://m.youtube.com/watch?list=1&v=abcdefghijk", "https://youtube.com/live/abcdefghijk?x=1"):
        assert source_key(url) == "youtube-abcdefghijk"
    assert source_key("https://vimeo.com/1") == source_key(" https://vimeo.com/1 ") != source_key("https://vimeo.com/2")


def old_project(tmp_path, video, segments, plans, pid="youtube-old"):
    """A project as the previous version saved it, with the video in the cache."""
    cached = tmp_path / "cache" / "videos" / f"{pid}.mp4"
    cached.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(video, cached)
    clips = [{"id": cid, "start": 0.5, "end": 4.0, "title": cid} for cid in plans]
    ProjectStore().save(
        {"id": pid, "source": {"path": str(cached), "id": pid, "title": "Antigo", "original": "https://x"}, "duration": 6.0, "clips": clips, "plans": plans},
        {"text": "", "language": "pt", "segments": segments},
    )
    return cached


def test_old_projects_are_upgraded_when_opened(client, video, tmp_path):
    # "Então" is marked from 1.6 s, but the sound only comes back at 2.9 s.
    words = [("Você", 0.5, 1.6), ("Então", 1.6, 3.4), ("ande.", 3.4, 4.0)]
    segments = [{"start": 0.5, "end": 4.0, "text": "x", "words": [{"word": w, "start": a, "end": b} for w, a, b in words]}]
    block = {"id": "b", "hidden": False, "words": [{"t0": a, "t1": b, "text": w} for w, a, b in words]}
    plan = {"cuts": [{"start": 0.5, "end": 4.0}], "captions": [block], "captions_max_words": 3, "normalize_audio": False}
    translated = {**plan, "clip_id": "t", "translation": {"language": "es", "captions": True}}
    plans = {"auto": {**plan, "clip_id": "auto"}, "hand": {**plan, "clip_id": "hand", "captions_edited": True}, "t": translated}
    cached = old_project(tmp_path, video, segments, plans)
    client.send("open_project", project="youtube-old")
    data = client.wait("analyzed")["data"]
    assert not cached.exists() and Path(data["source"]["path"]).parent.name == "youtube-old"

    starts = {cid: [b["words"][0]["t0"] for b in p["captions"]] for cid, p in data["plans"].items()}
    assert starts["auto"][1] == pytest.approx(2.9, abs=0.08)
    assert starts["hand"] == [0.5]  # arranged by hand
    assert {w["t0"] for b in data["plans"]["t"]["captions"] for w in b["words"]} == {0.5, 1.6, 3.4}
    assert data["plans"]["auto"]["normalize_audio"] is False
    assert ProjectStore().load("youtube-old")[1]["aligned"] is True


def test_an_old_cached_video_used_by_two_projects_serves_both(client, video, tmp_path, segments):
    cached = old_project(tmp_path, video, segments, {})
    store = ProjectStore()
    project, transcript = store.load("youtube-old")
    store.save({**project, "id": "youtube-old-part"}, transcript)
    for pid in ("youtube-old", "youtube-old-part"):
        client.send("open_project", project=pid)
        assert Path(client.wait("analyzed")["data"]["source"]["path"]).parent.name == pid
    assert not cached.exists()


def test_new_clips_come_with_the_volume_normalized(client, video, tmp_path):
    data = analyze(client, video, tmp_path)
    assert client.ask("plan_clip", clip=data["proposals"][0], settings=SETTINGS)["plan"]["normalize_audio"] is True


# --- Export and import ------------------------------------------------------------------------


def test_a_project_travels_to_another_computer(client, video, tmp_path, monkeypatch):
    data = analyze(client, video, tmp_path)
    clip = data["proposals"][0]
    plan = client.ask("plan_clip", clip=clip, settings=SETTINGS)["plan"]
    plan.update(cuts=[{"start": 0.6, "end": 2.0}], edited=True)
    client.ask("save_work", project=data["project"], clips=[{**clip, "title": "Meu", "rendered": "C:/x/meu.mp4"}], plans={clip["id"]: plan})
    client.ask("save_settings", settings={**SETTINGS, "gemini_api_key": "segredo", "subtitles": {"max_words": 2}})
    target = tmp_path / "culto.semente"
    client.send("export_project", project=data["project"], path=str(target))
    assert client.wait("exported")["data"]["path"] == str(target)
    client.wait("done")
    with zipfile.ZipFile(target) as z:
        text = "".join(z.read(n).decode() for n in z.namelist() if n.endswith(".json"))
    assert "segredo" not in text and "videos" not in text and "C:/x" not in text and str(tmp_path.name) not in text

    monkeypatch.setenv("SEMENTE_DATA_DIR", str(tmp_path / "outro-pc"))
    there = Client()
    try:
        for expected in (data["project"], f"{data['project']}-2"):  # importing twice never mixes them
            there.send("import_project", path=str(target))
            assert there.wait("imported")["data"]["project"] == expected
            there.wait("done")
        there.send("open_project", project=data["project"])
        opened = there.wait("analyzed")["data"]
        assert opened["proposals"][0]["title"] == "Meu" and opened["proposals"][0]["rendered"] == ""
        moved = opened["plans"][clip["id"]]
        assert moved["cuts"] == [{"start": 0.6, "end": 2.0}] and moved["style"]["max_words"] == 2
        there.send("render", items=[{"clip": opened["proposals"][0], "plan": moved}], output_dir=str(tmp_path / "o2"), settings=SETTINGS)
        assert Path(there.wait("rendered")["data"]["paths"][0]).is_file()
    finally:
        there.server.close()


def packed(tmp_path, project, name="x.semente", **extra):
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("semente.json", json.dumps({"format": 1}))
        z.writestr("project.json", json.dumps(project))
        z.writestr("transcript.json", json.dumps({"segments": []}))
        z.writestr("video.mp4", b"video")
        for member, content in extra.items():
            z.writestr(member.replace("__", "/"), content)
    return path


GOOD = {"id": "abc", "source": {"id": "abc", "title": "T", "original": "T.mp4", "file": "video.mp4"}, "duration": 5, "clips": [], "plans": {}}


def test_importing_writes_only_inside_the_project(tmp_path):
    store = ProjectStore(tmp_path / "p" / "projects")
    path = packed(tmp_path, {**GOOD, "transcript_file": str(tmp_path / "alvo.txt")}, **{"..__..__fora.txt": "x", "dub__..__fora.txt": "x", "dub__ok.wav": "x"})
    pid = import_project(store, path)
    assert store.load(pid)[0]["transcript_file"] == ""
    assert not list(tmp_path.rglob("fora.txt")) and (store.dub_dir(pid) / "ok.wav").is_file()
    assert {p.name for p in (tmp_path / "p").iterdir()} == {"projects"}


@pytest.mark.parametrize("change", [{"id": "../../x"}, {"source": {**GOOD["source"], "file": "../video.mp4"}}, {"plans": {"c": {"cuts": []}}}, {"clips": "x"}])
def test_a_damaged_file_leaves_nothing_behind(tmp_path, change):
    store = ProjectStore(tmp_path / "projects")
    with pytest.raises(ValueError):
        import_project(store, packed(tmp_path, {**GOOD, **change}))
    (tmp_path / "zip.semente").write_bytes(b"nada")
    with pytest.raises(ValueError, match="não é um projeto"):
        import_project(store, tmp_path / "zip.semente")
    assert store.list() == [] and not list(tmp_path.glob("importando-*"))


def test_cancelling_an_export_leaves_no_half_file(tmp_path, video):
    store = ProjectStore(tmp_path / "projects")
    project = {**GOOD, "source": {"id": "abc", "title": "T", "original": str(video), "path": str(video)}}
    store.save(project, {"segments": []})
    target = tmp_path / "t.semente"
    target.write_bytes(b"anterior")

    def stop(*_):
        raise RuntimeError("cancelado")

    with pytest.raises(RuntimeError, match="cancelado"):
        export_project(store, "abc", target, {}, progress=stop)
    assert target.read_bytes() == b"anterior" and [p.name for p in tmp_path.glob("t.semente*")] == ["t.semente"]
