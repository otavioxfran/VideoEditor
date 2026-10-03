import sys
import os
import json
import shutil
import logging
import argparse
import webbrowser
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent))

# Ensure UTF-8 output on Windows console
if sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from config.settings import (
    DEFAULT_WHISPER_MODEL, WHISPER_DEVICE, WHISPER_COMPUTE_TYPE,
    SERVER_HOST, SERVER_PORT, SOURCE_VIDEOS_DIR, JOBS_DIR,
    ALLOWED_VIDEO_EXTENSIONS
)
from video_editor.core.security import assert_safe_write_path
from video_editor.core.job_manager import JobManager, JobContext, format_size
from video_editor.core.audio_extractor import AudioExtractor
from video_editor.core.vad import SilenceDetector
from video_editor.core.transcriber import Transcriber
from video_editor.core.segmenter import Segmenter
from video_editor.core.title_generator import TitleGenerator
from video_editor.analyzer.pipeline import AnalysisPipeline
from video_editor.cut_engine.srt_generator import SRTGenerator
from video_editor.cut_engine.ffmpeg_renderer import FFmpegRenderer
from video_editor.server.app import app, set_project_state

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("VideoEditorCLI")

def list_source_videos_cli():
    """CLI command to list videos found in D:\\Videos (READ-ONLY)."""
    jm = JobManager()
    videos = jm.list_source_videos()

    print("=" * 70)
    print(f"📁 Filmoteca de Brutos (READ-ONLY): {SOURCE_VIDEOS_DIR}")
    print("=" * 70)

    if not videos:
        print("  Nenhum vídeo suportado encontrado.")
        print(f"  Extensões compatíveis: {', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}")
        print("=" * 70)
        return

    for i, v in enumerate(videos, start=1):
        print(f"[{i:02d}] {v['filename']}")
        print(f"     Tamanho:       {v['size_formatted']} ({v['size_bytes']:,} bytes)")
        print(f"     Modificado em: {v['modified_at']}")
        print(f"     Caminho:       {v['path']}")
        print()

    print("=" * 70)
    print("Para iniciar o processamento de um bruto com segurança, execute:")
    print(f'python cli.py process "{videos[0]["path"]}"')
    print("=" * 70)

def process_video(
    video_path: str,
    mode: str = "FAST_READONLY",
    whisper_model: str = DEFAULT_WHISPER_MODEL,
    device: str = WHISPER_DEVICE,
    compute_type: str = WHISPER_COMPUTE_TYPE,
    compute_sha256: bool = False,
    render_now: bool = False,
    open_browser: bool = True
):
    # Resolve input path: check direct path or fallback to SOURCE_VIDEOS_DIR
    v_path = Path(video_path).resolve()
    if not v_path.exists():
        fallback_path = SOURCE_VIDEOS_DIR / video_path
        if fallback_path.exists():
            v_path = fallback_path
        else:
            logger.error(f"Arquivo não encontrado: '{video_path}' nem em '{fallback_path}'")
            sys.exit(1)

    print("=" * 70)
    print("🎬 VideoEditor MVP - Assistente Local de Pré-Edição & Auditoria")
    print("=" * 70)
    print(f"Arquivo de Origem: {v_path}")
    print(f"Origem Protegida: {SOURCE_VIDEOS_DIR} (100% READ-ONLY)")
    print(f"Modo do Job:      {mode}")
    print(f"Workspace Jobs:   {JOBS_DIR}")
    print(f"Modelo Whisper:   {whisper_model} ({device} / {compute_type})")
    print("-" * 70)

    # 1. Criação do Job e Configuração
    print("\n[1/6] 📋 Criando Job e configurando workspace isolado...")
    job_mgr = JobManager()
    try:
        job = job_mgr.create_job(v_path, mode=mode, compute_sha256=compute_sha256)
    except Exception as e:
        logger.error(f"Falha ao criar workspace do job: {e}")
        sys.exit(1)

    print(f"  ✓ Pasta do Job criada: {job.job_dir}")
    if job.mode == "FAST_READONLY":
        print(f"  ⚡ Modo FAST_READONLY: leitura direta de '{job.input_video.name}' ({format_size(job.input_video.stat().st_size)}) sem cópia prévia")
    else:
        print(f"  📦 Modo SAFE_COPY: cópia validada '{job.input_video.name}' ({format_size(job.input_video.stat().st_size)})")
    print(f"  ✓ source_info.json gravado com sucesso.")
    print(f"  🔒 Arquivo original em D:\\Videos permanece 100% intocado!")

    # A partir daqui, TODO processamento opera estritamente sobre job.input_video
    working_video = job.input_video


    # 2. Extração de áudio e metadados
    print("\n[2/6] 🔊 Extraindo áudio e metadados com FFmpeg a partir da cópia...")
    extractor = AudioExtractor()
    media_info = extractor.get_media_info(working_video)
    extractor.extract_audio_wav(working_video, job.wav_path)
    print(f"  ✓ Duração: {media_info['duration']:.2f}s | Resolução: {media_info['width']}x{media_info['height']} @ {media_info['fps']}fps")
    print(f"  ✓ Áudio WAV extraído em: {job.wav_path}")

    # 3. Detecção de silêncios
    print("\n[3/6] 🤫 Detectando intervalos de silêncio...")
    silence_detector = SilenceDetector()
    silences = silence_detector.detect_silences(job.wav_path)
    print(f"  ✓ {len(silences)} pausas acústicas detectadas.")

    # 4. Transcrição com timestamps precisos por palavra
    print("\n[4/6] 📝 Transcrevendo áudio com faster-whisper...")
    transcriber = Transcriber(model_size=whisper_model, device=device, compute_type=compute_type)
    raw_whisper_segments = transcriber.transcribe(job.wav_path)
    print(f"  ✓ {len(raw_whisper_segments)} segmentos brutos extraídos.")

    # 5. Segmentação e Análise
    print("\n[5/6] 🧠 Segmentando orações e executando auditoria de riscos e cortes mecânicos...")
    segmenter = Segmenter()
    segments = segmenter.segment_transcript(raw_whisper_segments, silences)

    pipeline = AnalysisPipeline()
    decisions_doc = pipeline.run(
        raw_segments=segments,
        media_info=media_info,
        whisper_model=whisper_model,
        whisper_device=device
    )

    # 5.1. Gerar display_title amigável e sugestões de títulos para YouTube
    from video_editor.core.llm.resource_manager import get_llm_resource_manager
    rm = get_llm_resource_manager()
    with rm.session(task_name=f"CLI Process Video {job.job_id}"):
        transcript_text = " ".join(s.get("text", "") for s in raw_whisper_segments)
        title_gen = TitleGenerator()
        metadata = title_gen.generate_titles(
            transcript_text=transcript_text,
            source_filename=working_video.name,
            job_dir=job.job_dir
        )

    # Gravar transcript.json bruto
    with open(job.transcript_json_path, "w", encoding="utf-8") as f:
        json.dump(raw_whisper_segments, f, ensure_ascii=False, indent=2)

    # Gravar transcript.srt original
    srt_generator = SRTGenerator()
    srt_generator.export_srt(
        [s.model_dump() for s in decisions_doc.segments],
        job.transcript_srt_path,
        cut_mode=False
    )

    # Gravar decisions.json enriquecido com metadados
    doc_dict = decisions_doc.model_dump()
    doc_dict["job_metadata"] = metadata
    doc_dict["job_id"] = job.job_id

    with open(job.decisions_json_path, "w", encoding="utf-8") as f:
        json.dump(doc_dict, f, ensure_ascii=False, indent=2)

    # Copiar review.html para a pasta review/ do job
    source_review_html = Path(__file__).resolve().parent / "ui" / "review.html"
    if source_review_html.exists():
        shutil.copy2(source_review_html, job.review_html_path)

    print(f"  ✓ decisions.json salvo em: {job.decisions_json_path}")
    print(f"  ✓ transcript.srt salvo em:  {job.transcript_srt_path}")
    print(f"  ✓ job_metadata.json salvo:  {job.job_dir / 'job_metadata.json'}")
    print(f"  ✓ Painel de review em:     {job.review_html_path}")

    # Exibir resumo no terminal
    s = decisions_doc.summary
    print("\n" + "=" * 70)
    print("📊 RESUMO DA AUDITORIA DO JOB")
    print("=" * 70)
    print(f"• Job ID:           {job.job_id}")
    print(f"• Título Sugerido:  {metadata.get('display_title') or working_video.stem}")
    print(f"• Duração Original: {s.original_duration_seconds:.2f}s")
    print(f"• Duração Sugerida: {s.suggested_duration_seconds:.2f}s")
    print(f"• Tempo Cortável (Automático): {s.total_removed_seconds:.2f}s ({s.auto_cuts_count} trechos)")
    print(f"• Alertas para Revisão Humana: {s.flags_count}")
    print(f"  - Risco ALTO:  {s.risk_breakdown.get('HIGH', 0)}")
    print(f"  - Risco MÉDIO: {s.risk_breakdown.get('MEDIUM', 0)}")
    print(f"  - Risco BAIXO: {s.risk_breakdown.get('LOW', 0)}")
    print("=" * 70)

    if metadata.get("youtube_titles"):
        print("\n💡 TÍTULOS SUGERIDOS PARA YOUTUBE:")
        for t in metadata["youtube_titles"]:
            if isinstance(t, dict):
                print(f"  [{t.get('style', 'Título')}]: \"{t.get('title')}\"")
            else:
                print(f"  - \"{t}\"")
        print("=" * 70)

    if decisions_doc.flags:
        print("\n⚠️ PRINCIPAIS ALERTAS DETECTADOS:")
        for f in decisions_doc.flags:
            print(f"  [{f.risk_level.value}] {f.category.value} ({f.start_time:.1f}s - {f.end_time:.1f}s)")
            print(f"    Texto: \"{f.transcript}\"")
            print(f"    Motivo: {f.reason}")
            if f.optional_safer_wording:
                print(f"    Sugestão: \"{f.optional_safer_wording}\"")
            print()

    # Se --render-now foi solicitado, renderiza direto na pasta output do job
    if render_now:
        print("\n[6/6] 🎥 Renderizando rough cut definitivo...")
        renderer = FFmpegRenderer()

        keep_intervals = [
            {"start": seg.start_time, "end": seg.end_time}
            for seg in decisions_doc.segments if seg.status != "CUT_AUTO"
        ]

        renderer.render_rough_cut(
            input_video=working_video,
            keep_intervals=keep_intervals,
            output_video=job.output_video_path,
            total_duration=media_info["duration"]
        )

        # Atualizar transcript.srt reindexado para a timeline cortada
        srt_generator.export_srt(
            [seg.model_dump() for seg in decisions_doc.segments],
            job.output_dir / "output_roughcut.srt",
            cut_mode=True
        )

        print(f"  ✓ Rough cut renderizado: {job.output_video_path}")
        print(f"  ✓ Legenda sincronizada:  {job.output_dir / 'output_roughcut.srt'}")
        print("\n✨ Processamento concluído com sucesso!")
        return

    # Iniciar servidor local para revisão interativa
    print("\n🌐 Iniciando painel de revisão local...")
    set_project_state(
        project_dir=job.job_dir,
        video_path=working_video,
        decisions_path=job.decisions_json_path,
        job_context=job
    )

    url = f"http://{SERVER_HOST}:{SERVER_PORT}/review.html?job_id={job.job_id}"
    print(f"\n👉 Acesse o painel de auditoria em: {url}")
    print("   Pressione Ctrl+C no terminal quando terminar a revisão.\n")

    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    import uvicorn
    uvicorn.run(app, host=SERVER_HOST, port=SERVER_PORT, log_level="warning")

def is_port_in_use(host: str, port: int) -> bool:
    """Checks if a local TCP port is already open."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0

def studio_cli(open_browser: bool = True):
    """
    Subcommand: studio
    Starts backend and opens Studio Dashboard Home in browser.
    Reuses existing instance without port conflict error if already active.
    """
    import threading
    import time

    url = f"http://{SERVER_HOST}:{SERVER_PORT}/"

    print("=" * 70)
    print("🎬 VideoEditor Studio - Central Local de Produção & Auditoria")
    print("=" * 70)
    print(f"📁 Filmoteca (READ-ONLY): {SOURCE_VIDEOS_DIR}")
    print(f"💼 Workspace de Jobs:    {JOBS_DIR}")
    print(f"🌐 Studio Dashboard:     {url}")
    print("=" * 70)

    if is_port_in_use(SERVER_HOST, SERVER_PORT):
        print("\n✨ Servidor VideoEditor Studio já está rodando nesta porta!")
        print(f"👉 Abrindo Dashboard no navegador: {url}\n")
        if open_browser:
            webbrowser.open(url)
        return

    print("\n🚀 Iniciando servidor Studio local...")
    print("   Pressione Ctrl+C para encerrar quando terminar.\n")

    if open_browser:
        def _delayed_open():
            time.sleep(1.0)
            webbrowser.open(url)
        threading.Thread(target=_delayed_open, daemon=True).start()

    import uvicorn
    uvicorn.run(app, host=SERVER_HOST, port=SERVER_PORT, log_level="warning")

def main():
    parser = argparse.ArgumentParser(description="VideoEditor MVP - Local AI Video Pre-Editor & Auditor")
    subparsers = parser.add_subparsers(dest="command")

    # Command: studio
    studio_parser = subparsers.add_parser("studio", help="Inicia o Studio Dashboard local para gerenciar e auditar vídeos de D:\\Videos")
    studio_parser.add_argument("--no-browser", action="store_true", help="Não abre o navegador automaticamente")

    # Command: list-videos
    subparsers.add_parser("list-videos", help="Lista os vídeos brutos encontrados na filmoteca D:\\Videos (READ-ONLY)")

    # Command: process
    process_parser = subparsers.add_parser("process", help="Processa corte mecânico e auditoria de riscos em vídeo bruto de D:\\Videos")
    process_parser.add_argument("video", help="Nome ou caminho do arquivo de vídeo (ex: 'D:\\Videos\\vorcaro.mp4' ou 'vorcaro.mp4')")
    process_parser.add_argument("--mode", choices=["FAST_READONLY", "SAFE_COPY"], default="FAST_READONLY", help="Modo do Job: FAST_READONLY (padrão, início imediato sem cópia) ou SAFE_COPY (cópia integral)")
    process_parser.add_argument("--safe-copy", action="store_true", help="Atalho para forçar o modo SAFE_COPY (cópia integral no workspace)")
    process_parser.add_argument("--model", "-m", default=DEFAULT_WHISPER_MODEL, help="Modelo faster-whisper (tiny, base, small, medium, large-v3)")
    process_parser.add_argument("--device", "-d", default=WHISPER_DEVICE, help="Dispositivo (cuda ou cpu)")
    process_parser.add_argument("--compute-type", default=WHISPER_COMPUTE_TYPE, help="Tipo de computação (float16, int8_float16, int8)")
    process_parser.add_argument("--sha256", action="store_true", help="Calcula hash SHA-256 durante a validação da cópia (mais lento em arquivos gigantes)")
    process_parser.add_argument("--render-now", action="store_true", help="Renderiza o rough cut imediatamente sem abrir o painel de revisão")
    process_parser.add_argument("--no-browser", action="store_true", help="Não abre o navegador automaticamente")

    # Command: serve
    serve_parser = subparsers.add_parser("serve", help="Inicia o servidor de revisão para um job ou decisions.json existente")
    serve_parser.add_argument("video", help="Caminho do vídeo do workspace (ex: input_original.mp4)")
    serve_parser.add_argument("--decisions", "-j", required=True, help="Caminho do arquivo decisions.json do job")
    serve_parser.add_argument("--no-browser", action="store_true", help="Não abre o navegador")

    args = parser.parse_args()

    if args.command == "studio":
        studio_cli(open_browser=not args.no_browser)
    elif args.command == "list-videos":
        list_source_videos_cli()
    elif args.command == "process":
        effective_mode = "SAFE_COPY" if args.safe_copy else args.mode
        process_video(
            video_path=args.video,
            mode=effective_mode,
            whisper_model=args.model,
            device=args.device,
            compute_type=args.compute_type,
            compute_sha256=args.sha256,
            render_now=args.render_now,
            open_browser=not args.no_browser
        )

    elif args.command == "serve":
        v_path = Path(args.video).resolve()
        j_path = Path(args.decisions).resolve()
        set_project_state(
            project_dir=j_path.parent.parent if j_path.parent.name == "analysis" else j_path.parent,
            video_path=v_path,
            decisions_path=j_path
        )
        url = f"http://{SERVER_HOST}:{SERVER_PORT}"
        print(f"Iniciando servidor de revisão em: {url}")
        if not args.no_browser:
            webbrowser.open(url)
        import uvicorn
        uvicorn.run(app, host=SERVER_HOST, port=SERVER_PORT)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
