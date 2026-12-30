import pytest

yt_dlp = pytest.importorskip("yt_dlp")

from engine.media.download import attempts_for, get_source  # noqa: E402

URL = "https://www.youtube.com/watch?v=abc"
FORBIDDEN = "\x1b[0;31mERROR:\x1b[0m unable to download video data: HTTP Error 403: Forbidden"


@pytest.fixture
def site(monkeypatch):
    """Fake yt-dlp: each call takes the next answer, an error or the height of the video."""
    calls: list[dict] = []
    answers: list = []

    class FakeYDL:
        def __init__(self, options):
            self.options = options
            calls.append(options)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def extract_info(self, _url, download):
            from pathlib import Path

            answer = answers.pop(0)
            target = Path(self.options["outtmpl"].replace("%(ext)s", "mp4"))
            partial = target.with_name(target.name + ".part")
            assert not partial.exists(), "a new attempt must not continue another format's file"
            if isinstance(answer, Exception):
                partial.write_bytes(b"half")
                raise answer
            target.write_bytes(b"video")
            return {
                "id": "abc",
                "title": "Mensagem",
                "extractor_key": "Youtube",
                "height": answer,
                "requested_downloads": [{"filepath": str(target)}],
            }

    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    return calls, answers


def refused():
    return yt_dlp.utils.DownloadError(FORBIDDEN)


def test_first_way_works_without_trying_others(site, tmp_path):
    calls, answers = site
    answers.append(1080)
    source = get_source(URL, log=lambda _m: None, cache_dir=tmp_path)
    assert source.path.read_bytes() == b"video" and source.id == "youtube-abc"
    assert len(calls) == 1


def test_403_moves_on_to_the_stream(site, tmp_path):
    calls, answers = site
    answers += [refused(), 1080]
    log: list[str] = []
    source = get_source(URL, log=log.append, cache_dir=tmp_path)
    assert source.path.is_file()
    assert len(calls) == 2 and calls[1]["format"].startswith("bestvideo[protocol^=m3u8]")
    assert any("outra forma (2 de 4)" in line for line in log)
    assert not any("\x1b" in line for line in log)
    # The next run comes from the cache.
    get_source(URL, log=log.append, cache_dir=tmp_path)
    assert len(calls) == 2


def test_warns_when_only_low_quality_is_left(site, tmp_path):
    _, answers = site
    answers += [refused(), refused(), refused(), 360]
    log: list[str] = []
    get_source(URL, log=log.append, cache_dir=tmp_path)
    assert any("360p" in line and "Atenção" in line for line in log)


def test_every_way_refused_explains_what_to_do(site, tmp_path):
    calls, answers = site
    answers += [refused() for _ in attempts_for(URL)]
    with pytest.raises(RuntimeError, match="arquivo do computador.*403"):
        get_source(URL, log=lambda _m: None, cache_dir=tmp_path)
    assert len(calls) == 4
    assert not list((tmp_path / "videos").iterdir())


def test_private_video_is_not_retried(site, tmp_path):
    calls, answers = site
    answers.append(yt_dlp.utils.DownloadError("ERROR: [youtube] abc: Private video. Sign in"))
    with pytest.raises(RuntimeError, match="Private video"):
        get_source(URL, log=lambda _m: None, cache_dir=tmp_path)
    assert len(calls) == 1


def test_cancel_stops_between_attempts(site, tmp_path):
    calls, answers = site
    answers += [refused(), 1080]

    def progress(_pct, _detail):
        if calls:
            raise RuntimeError("cancelado")

    with pytest.raises(RuntimeError, match="cancelado"):
        get_source(URL, log=lambda _m: None, progress=progress, cache_dir=tmp_path)
    assert len(calls) == 1


def test_other_sites_skip_the_youtube_players():
    assert len(attempts_for("https://vimeo.com/1")) == 2
    assert len(attempts_for("https://youtu.be/abc")) == 4
