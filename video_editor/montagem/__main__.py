"""CLI da montagem por roteiro: preparar, decidir, aplicar e conferir."""
import argparse
import json
import sys
from pathlib import Path

from video_editor import storage, verbatim
from video_editor.montagem import aplicar as aplicar_mod
from video_editor.montagem import bordas, conferencia, frases, roteiro
from video_editor.montagem.roteiro import MontagemErro
from video_editor.tropecos import audio


def _jobs(args):
    from video_editor.server.app import app
    if getattr(args, 'jobs_dir', None):
        from video_editor.jobs import Jobs
        return Jobs(Path(args.jobs_dir).resolve(), app.state.jobs.source_dir)
    return app.state.jobs


def _ler_json(caminho, descricao):
    caminho = Path(caminho)
    if not caminho.is_file():
        raise MontagemErro(f'{descricao} não encontrado: {caminho}')
    try:
        return json.loads(caminho.read_text(encoding='utf-8'))
    except (OSError, ValueError) as erro:
        raise MontagemErro(f'Não foi possível ler {descricao} ({caminho}): {erro}') from erro


def _ler_decisao(jobs, job_id, caminho=None):
    if caminho:
        decisao = _ler_json(caminho, 'Arquivo de decisão')
    else:
        destino = jobs.path(job_id, roteiro.DECISAO)
        if not destino.is_file():
            raise MontagemErro(
                'Decisão de montagem não encontrada em editorial/montagem-decisao.json. '
                'Rode `preparar` para gerar o roteiro ou `decidir` para a IA decidir.'
            )
        try:
            decisao = jobs.read(job_id, roteiro.DECISAO)
        except (OSError, ValueError) as erro:
            raise MontagemErro(f'Não foi possível ler a decisão de montagem: {erro}') from erro
    return decisao


def _planejar(jobs, job_id, caminho_decisao=None):
    job = jobs.info(job_id)
    palavras = roteiro.palavras_do_job(jobs, job_id)
    lista_frases = frases.frases(palavras)
    decisao = _ler_decisao(jobs, job_id, caminho_decisao)
    roteiro.validar_decisao(decisao, lista_frases)
    amostras = audio.obter_audio(jobs, job_id, job)
    cortes = bordas.planejar_cortes(palavras, lista_frases, decisao, amostras, audio.SR)
    return palavras, lista_frases, decisao, cortes


def _mapa(args):
    return Path(args.mapa) if args.mapa else None


def _garantir_extras(args, jobs):
    if getattr(args, 'sem_extras', False):
        return None
    return verbatim.garantir_extras(jobs, args.job, log=print)


def _comando_preparar(args):
    jobs = _jobs(args)
    _garantir_extras(args, jobs)
    texto = roteiro.preparar(jobs, args.job, mapa=_mapa(args), log=print)
    print(f'Roteiro pronto ({len(texto.splitlines())} linhas).')
    return 0


def _comando_decidir(args):
    jobs = _jobs(args)
    _garantir_extras(args, jobs)
    decisao = roteiro.decidir_ia(
        jobs, args.job, mapa=_mapa(args), modelo=args.modelo,
        timeout=args.timeout, log=print,
    )
    print(f"Decisão: {len(decisao.get('cortar', []))} corte(s) e "
          f"{len(decisao.get('pausas', []))} pausa(s).")
    return 0


def _comando_extras(args):
    jobs = _jobs(args)
    resultado = verbatim.garantir_extras(jobs, args.job, refazer=args.refazer, log=print)
    print(f"Extras: pretendido={resultado.get('pretendido')}, cohere={resultado.get('cohere')}.")
    return 0


def _comando_aplicar(args):
    jobs = _jobs(args)
    _palavras, _lista, _decisao, cortes = _planejar(jobs, args.job, args.decisao)
    resultado = aplicar_mod.aplicar(
        jobs, args.job, cortes, log=print, seco=args.seco,
    )
    if resultado['seco']:
        print('--seco: a edição não foi alterada.')
    return 0


def _comando_conferir(args):
    jobs = _jobs(args)
    palavras = roteiro.palavras_do_job(jobs, args.job)
    lista_frases = frases.frases(palavras)
    decisao = _ler_decisao(jobs, args.job, args.decisao)
    roteiro.validar_decisao(decisao, lista_frases)
    decididas = conferencia.palavras_decididas(palavras, lista_frases, decisao)
    dado = _ler_json(args.final_fala, 'Transcrição final')
    if isinstance(dado, dict):
        final = dado.get('palavras')
    else:
        final = dado
    if not isinstance(final, list):
        raise MontagemErro(
            'A transcrição final precisa ser uma lista de palavras ou um objeto '
            'com a chave "palavras".'
        )
    if args.pular_inicio:
        # O gancho repete um trecho no começo do final: não é sobra.
        final = [w for w in final if float(w.get('s', 0)) >= args.pular_inicio]
    resultado = conferencia.conferir(decididas, final)
    markdown = resultado.get('markdown') or conferencia.texto_markdown(resultado)
    print(markdown, end='')
    destino = jobs.path(args.job, 'editorial/montagem-conferencia.md')
    storage.write_text(destino, markdown)
    return 0


def _parser():
    parser = argparse.ArgumentParser(
        prog='python -m video_editor.montagem',
        description='Montagem por roteiro: decide pela fala inteira e corta no silêncio real.',
    )
    sub = parser.add_subparsers(dest='comando', required=True)

    p = sub.add_parser('preparar', help='escreve o roteiro numerado para leitura humana/IA')
    p.add_argument('job', metavar='JOB', help='id do job')
    p.add_argument('--mapa', metavar='ARQUIVO', help='texto livre do mapa mental')
    p.add_argument('--sem-extras', action='store_true',
                   help='não gera as transcrições extras pretendido e Cohere')
    p.add_argument('--jobs-dir', metavar='PASTA', help='pasta de jobs alternativa')
    p.set_defaults(func=_comando_preparar)

    p = sub.add_parser('decidir', help='pede a decisão em JSON ao OpenCode')
    p.add_argument('job', metavar='JOB', help='id do job')
    p.add_argument('--mapa', metavar='ARQUIVO', help='texto livre do mapa mental')
    p.add_argument('--modelo', metavar='M', help='modelo do OpenCode (padrão do módulo)')
    p.add_argument('--timeout', metavar='S', type=float, help='tempo limite em segundos')
    p.add_argument('--sem-extras', action='store_true',
                   help='não gera as transcrições extras pretendido e Cohere')
    p.add_argument('--jobs-dir', metavar='PASTA', help='pasta de jobs alternativa')
    p.set_defaults(func=_comando_decidir)

    p = sub.add_parser('extras', help='gera só as transcrições extras (pretendido e Cohere)')
    p.add_argument('job', metavar='JOB', help='id do job')
    p.add_argument('--refazer', action='store_true', help='ignora o cache e transcreve de novo')
    p.add_argument('--jobs-dir', metavar='PASTA', help='pasta de jobs alternativa')
    p.set_defaults(func=_comando_extras)

    p = sub.add_parser('aplicar', help='restaura a mídia e aplica os cortes da decisão')
    p.add_argument('job', metavar='JOB', help='id do job')
    p.add_argument('--decisao', metavar='ARQUIVO', help='decisão alternativa em JSON')
    p.add_argument('--seco', action='store_true', help='mostra o plano sem alterar a edição')
    p.add_argument('--jobs-dir', metavar='PASTA', help='pasta de jobs alternativa')
    p.set_defaults(func=_comando_aplicar)

    p = sub.add_parser('conferir', help='confere o texto decidido contra a fala do vídeo final')
    p.add_argument('job', metavar='JOB', help='id do job')
    p.add_argument('--final-fala', metavar='ARQUIVO', required=True,
                   help='transcrição literal do vídeo final (JSON com "palavras")')
    p.add_argument('--decisao', metavar='ARQUIVO', help='decisão alternativa em JSON')
    p.add_argument('--pular-inicio', metavar='S', type=float, default=0.0,
                   help='ignora a fala final antes de S segundos (o gancho)')
    p.add_argument('--jobs-dir', metavar='PASTA', help='pasta de jobs alternativa')
    p.set_defaults(func=_comando_conferir)
    return parser


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (MontagemErro, ValueError, OSError) as erro:
        print(f'Erro: {erro}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
