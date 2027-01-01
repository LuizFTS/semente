"""Command line: ``semente URL_OR_FILE [options]``."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import unicodedata
from pathlib import Path

from engine import __version__
from engine.ai.clips import Clip, join_hashtags, validate_clip
from engine.core.config import MODEL_FIELDS, Settings
from engine.core.timeparse import format_time, parse_range, parse_time


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="semente",
        description="Transforme um vídeo longo em Shorts verticais com legendas, escolhidos por IA.",
        epilog="Toda opção também pode ser definida por variáveis de ambiente ou arquivo .env (veja o README).",
    )
    p.add_argument("source", help="URL do YouTube (ou qualquer site suportado pelo yt-dlp), ou arquivo de vídeo local")
    p.add_argument(
        "-o",
        "--output",
        default=None,
        help="arquivo de saída; com vários Shorts, adiciona _1, _2… (padrão: output/<título>.mp4, sem sobrescrever)",
    )
    p.add_argument("-n", "--count", type=int, default=None, help="criar só os N melhores, seja qual for a nota (padrão: todos que alcançarem a nota mínima)")
    p.add_argument("--min-score", type=float, default=None, help="nota mínima dos trechos, de 0 a 10 (padrão: 8.5)")
    p.add_argument("--start", help="renderizar este trecho sem consultar a IA, ex.: 120 ou 2:00")
    p.add_argument("--end", help="fim do trecho para --start, ex.: 155 ou 2:35")
    p.add_argument("-y", "--yes", action="store_true", help="não perguntar: renderizar as propostas da IA")
    p.add_argument("--min-seconds", type=float, default=None, help="duração mínima do Short (padrão: 30)")
    p.add_argument("--max-seconds", type=float, default=None, help="duração máxima do Short (padrão: 60)")

    ai = p.add_argument_group("IA")
    ai.add_argument("--backend", choices=[*MODEL_FIELDS, "none"], help="backend de LLM; openai = servidor local ou compatível, none = sem IA (env CEREBRO_BACKEND)")
    ai.add_argument("--model", help="modelo de LLM do backend escolhido (env GEMINI_MODEL, OPENAI_MODEL, OPENAI_CLOUD_MODEL ou ANTHROPIC_MODEL)")
    ai.add_argument(
        "--chunk-chars",
        type=int,
        help="dividir transcrições maiores que esta quantidade de caracteres (env MAX_TRANSCRIPT_CHARS)",
    )

    tr = p.add_argument_group("transcrição")
    tr.add_argument("--lang", help="idioma falado, ex.: pt, es ou en (padrão: detectar automaticamente)")
    tr.add_argument("--whisper-engine", choices=["openai-whisper", "faster-whisper"])
    tr.add_argument("--whisper-model", help="tiny, base, small, medium, large-v3… (padrão: base)")
    tr.add_argument("--whisper-api", action="store_true", help="usar um servidor whisper.cpp (WHISPER_API_URL)")
    tr.add_argument("--no-cache", action="store_true", help="transcrever novamente mesmo se houver cache")
    tr.add_argument("--range-start", help="início do período a processar (ex.: 45:00 ou 2700)")
    tr.add_argument("--range-end", help="fim do período a processar (ex.: 1:35:00 ou 5700)")

    out = p.add_argument_group("vídeo")
    out.add_argument(
        "--crop",
        choices=["auto", "smart", "center"],
        help="smart acompanha rostos (requer OpenCV); auto = smart se disponível (padrão)",
    )
    out.add_argument("--resolution", default=None, help="resolução de saída LxA (padrão: 1080x1920)")
    out.add_argument("--font", help="arquivo ou nome da fonte das legendas (padrão: Anton incluída)")
    out.add_argument("--words-per-caption", type=int, help="palavras exibidas por vez (padrão: 3)")
    out.add_argument(
        "--render-engine",
        choices=["ffmpeg", "moviepy"],
        help="motor de renderização (padrão: ffmpeg com libass, muito mais rápido)",
    )
    out.add_argument(
        "--encoder",
        choices=["auto", "libx264", "h264_nvenc", "h264_qsv", "h264_amf"],
        help="encoder H.264 (padrão: auto — detecta GPU automaticamente)",
    )
    out.add_argument(
        "--grade",
        choices=["none", "clean", "warm", "crisp", "soft_light", "custom"],
        help="preset de cor, iluminação e nitidez (padrão: clean)",
    )

    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def settings_from_args(args: argparse.Namespace) -> Settings:
    s = Settings.from_env()
    if args.backend:
        s.backend = args.backend
    if args.model:
        setattr(s, MODEL_FIELDS.get(s.backend, "openai_model"), args.model)
    if args.chunk_chars:
        s.chunk_chars = args.chunk_chars
    if args.lang:
        s.language = args.lang
    if args.whisper_engine:
        s.whisper_engine = args.whisper_engine
    if args.whisper_model:
        s.whisper_model = args.whisper_model
    if args.whisper_api:
        s.use_whisper_api = True
    if args.no_cache:
        s.use_cache = False
    if args.crop:
        s.crop = args.crop
    if args.resolution:
        try:
            w, h = (int(v) for v in args.resolution.lower().split("x"))
        except ValueError:
            raise SystemExit(
                f"--resolution deve ser LxA, por exemplo 1080x1920 (não {args.resolution!r})"
            ) from None
        s.width, s.height = w - w % 2, h - h % 2  # libx264 needs even sizes
    if args.font:
        s.subtitles.font = args.font
    if args.words_per_caption:
        s.subtitles.max_words = max(1, args.words_per_caption)
    if args.render_engine:
        s.render_engine = args.render_engine
    if args.encoder:
        s.video_encoder = args.encoder
    if args.grade:
        s.grade.preset = args.grade
    if args.count:
        s.count = max(1, args.count)
    if args.min_score is not None:
        s.min_score = args.min_score
    if args.min_seconds:
        s.min_seconds = args.min_seconds
    if args.max_seconds:
        s.max_seconds = args.max_seconds
    if s.min_seconds > s.max_seconds:
        raise SystemExit("--min-seconds não pode ser maior que --max-seconds")
    return s


def manual_clip(start: str, end: str, duration: float) -> Clip:
    clip = Clip(parse_time(start), parse_time(end), title="")
    problems = validate_clip(clip, duration, 0, float("inf"))
    if problems:
        raise ValueError("; ".join(problems))
    return clip


def show_proposals(clips: list[Clip]) -> None:
    print("\nPROPOSTA DE SHORT:" if len(clips) == 1 else f"\nPROPOSTAS DE SHORT ({len(clips)}):")
    for i, c in enumerate(clips, 1):
        score = f"Nota {c.score:g}  " if c.score else ""
        print(f" [{i}] {score}{c.title or '(Sem título)'}")
        print(f"     {format_time(c.start)} → {format_time(c.end)}  ({c.duration:.1f}s)")
        if c.reason:
            print(f"     {c.reason}")


def choose(clips: list[Clip], duration: float) -> list[Clip]:
    """Ask the user which clips to render. Returns [] to cancel."""
    if clips:
        hint = (
            "'s' (ou Enter) para criar"
            if len(clips) == 1
            else "'s' (ou Enter) para criar todos, números para escolher (ex.: 1,3)"
        )
    else:
        print("\nA IA não propôs nenhum trecho válido.")
        hint = "Informe os tempos manualmente"
    prompt = f"Gostou? {hint}, novos tempos (ex.: 120-140 ou 2:00-2:20), ou 'q' para sair: "
    while True:
        try:
            answer = input(prompt).strip().lower()
        except EOFError:
            print()
            return []
        if answer in ("q", "n", "no", "não", "nao", "sair", "salir", "quit"):
            return []
        if clips and answer in ("", "s", "si", "sí", "sim", "y", "yes"):
            return clips
        if clips and all(part.strip().isdigit() for part in answer.split(",")):
            picks = [int(part) for part in answer.split(",")]
            if all(1 <= n <= len(clips) for n in picks):
                return [clips[n - 1] for n in dict.fromkeys(picks)]
            print(f"   Escolha números entre 1 e {len(clips)}.")
            continue
        try:
            start, end = parse_range(answer)
            clip = Clip(start, end)
            problems = validate_clip(clip, duration, 0, float("inf"))
            if problems:
                raise ValueError("; ".join(problems))
            return [clip]
        except ValueError as exc:
            print(f"   Não entendi ({exc}). Tente novamente.")


def slugify(text: str, fallback: str = "corte") -> str:
    """Safe, readable file name from a title."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    if len(slug) > 60:
        slug = slug[:60].rsplit("-", 1)[0]
    return slug or fallback


def unique_path(folder: Path, name: str, suffix: str = ".mp4") -> Path:
    """First free name: a render never overwrites an existing file."""
    path, n = folder / f"{name}{suffix}", 2
    while path.exists():
        path, n = folder / f"{name}-{n}{suffix}", n + 1
    return path


def output_paths(output: Path, n: int) -> list[Path]:
    if n == 1:
        return [output]
    return [output.with_name(f"{output.stem}_{i}{output.suffix}") for i in range(1, n + 1)]


def write_metadata(path: Path, clip: Clip, source, dubbed: bool = False) -> None:
    data = {"source": source.title, "url_or_file": str(source.original), **clip.to_dict()}
    data["hashtags_text"] = join_hashtags(clip.hashtags)  # ready to paste
    data["dubbed"] = dubbed
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(args: argparse.Namespace) -> int:
    settings = settings_from_args(args)
    if bool(args.start) != bool(args.end):
        raise SystemExit("--start e --end devem ser usados juntos")

    # Import the heavy modules only once the arguments are valid.
    from engine.ai.llm import find_clips
    from engine.media.align import ensure_aligned
    from engine.media.download import get_source
    from engine.media.transcribe import transcribe
    from engine.render.ffmpeg_render import ffmpeg_available, probe_video, render_clip_ffmpeg

    use_ffmpeg = settings.render_engine == "ffmpeg" and ffmpeg_available()
    range_start = parse_time(args.range_start) if args.range_start else None
    range_end = parse_time(args.range_end) if args.range_end else None
    if range_start is not None and range_end is not None and range_end <= range_start:
        raise SystemExit("--range-end deve ser maior que --range-start")

    output = Path(args.output) if args.output else None
    folder = output.parent if output else Path("output")
    source = get_source(
        args.source,
        cache_dir=settings.cache_dir,
        cache_ttl_days=settings.cache_ttl_days,
        use_cache=settings.use_cache,
    )
    video = None
    try:
        if use_ffmpeg:
            duration = probe_video(source.path).duration
        else:
            from moviepy import VideoFileClip

            video = VideoFileClip(str(source.path))
            duration = video.duration

        if range_start is not None and range_start >= duration:
            raise ValueError(
                f"--range-start ({format_time(range_start)}) ultrapassa a duração do vídeo ({format_time(duration)})"
            )
        if range_end is not None and range_end > duration:
            range_end = duration
        if range_start is not None or range_end is not None:
            print(
                f"Período selecionado: {format_time(range_start or 0.0)} → "
                f"{format_time(range_end if range_end is not None else duration)}"
            )

        result = transcribe(source.path, source.id, settings, start=range_start, end=range_end)
        if use_ffmpeg:
            ensure_aligned(result, source.path)
        transcript_file = folder / f"{slugify(source.title, 'video')}-transcricao.txt"
        transcript_file.parent.mkdir(parents=True, exist_ok=True)
        transcript_file.write_text(f"Origem: {args.source}\n{result['text']}\n", encoding="utf-8")

        if args.start:
            selected = [manual_clip(args.start, args.end, duration)]
        else:
            proposals = find_clips(result["segments"], settings, duration=duration)
            if args.yes:
                if not proposals:
                    print(f"ERRO: Nenhum trecho chegou à nota {settings.min_score:g}. Use --min-score, --count ou --start/--end.")
                    return 1
                show_proposals(proposals)
                selected = proposals
            else:
                if proposals:
                    show_proposals(proposals)
                selected = choose(proposals, duration)
            if not selected:
                print("Cancelado.")
                return 0

        if not use_ffmpeg and video is None:
            from moviepy import VideoFileClip

            video = VideoFileClip(str(source.path))
        explicit = output_paths(output, len(selected)) if output else [None] * len(selected)
        for clip, chosen in zip(selected, explicit, strict=True):
            path = chosen or unique_path(folder, slugify(clip.title))
            print(f"\nRenderizando o Short {format_time(clip.start)} → {format_time(clip.end)} em {path}...")
            if use_ffmpeg:
                render_clip_ffmpeg(source.path, clip, result["segments"], path, settings)
            else:
                from engine.render.moviepy_render import render_clip

                render_clip(video, clip, result["segments"], path, settings)
            write_metadata(path.with_suffix(".json"), clip, source)
            print(f"Vídeo pronto: {path}")
            if clip.title or clip.description or clip.hashtags:
                print(f"   Título: {clip.title}")
                if clip.description:
                    print(f"   Descrição: {clip.description}")
                if clip.hashtags:
                    print(f"   Hashtags: {join_hashtags(clip.hashtags)}")
        return 0
    finally:
        if video is not None:
            video.close()
        if source.temp_dir is not None:
            shutil.rmtree(source.temp_dir, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except KeyboardInterrupt:
        print("\nCancelado.")
        return 130
    except (RuntimeError, ValueError, FileNotFoundError) as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
