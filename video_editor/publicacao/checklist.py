"""`CHECKLIST.md` do pacote: os passos no YouTube Studio, na ordem dos campos."""
from .regras import custo_tags, formatar_tempo


def _mmss(segundos):
    return formatar_tempo(segundos) if segundos else '—'


def montar_checklist(resultado):
    """Texto do checklist a partir do resultado da análise (com as pendências)."""
    caminhos = resultado.caminhos
    metadados = resultado.metadados
    erros = resultado.erros
    avisos = resultado.avisos
    pacote = caminhos.pacote
    thumb = metadados.thumb
    agendar = metadados.agendar_para

    linhas = [f'# Publicação — {caminhos.nome}', '']
    linhas.append(
        f'Pacote em `{pacote}`. Nada foi enviado ao YouTube: abra o YouTube Studio, '
        'arraste o `video.mp4` e cole os campos na ordem abaixo.'
    )
    linhas.append('')

    linhas += ['## Situação', '']
    if caminhos.final.is_file():
        linhas.append(f'- Vídeo: `video.mp4` (duração {_mmss(resultado.duracao)})')
    else:
        linhas.append('- Vídeo: **não encontrado** no pacote')
    linhas.append(f'- Título: {len(metadados.titulo)} caractere(s) (limite: 100)')
    linhas.append(
        f'- Descrição com capítulos: {len(resultado.descricao.encode("utf-8"))} byte(s) '
        '(limite: 5000)'
    )
    linhas.append(
        f'- Tags: {custo_tags(metadados.tags)} caractere(s) na contagem do YouTube '
        '(limite: 500)'
    )
    linhas.append(f'- Playlist: {metadados.playlist or "_(nenhuma definida)_"}')
    linhas.append(f'- Agendamento: {agendar or "_(publicar agora ou decidir depois)_"}')
    linhas.append(f'- Público-alvo: {"é para crianças" if metadados.feito_para_criancas else "não é para crianças"}')
    if metadados.conteudo_alterado_ou_sintetico is None:
        linhas.append('- Conteúdo alterado ou sintético: _(falta preencher)_')
    else:
        alterado = 'sim' if metadados.conteudo_alterado_ou_sintetico else 'não'
        linhas.append(f'- Conteúdo alterado ou sintético: {alterado}')
    linhas.append(f'- Thumb: {thumb or "_(nenhuma escolhida)_"}')
    linhas.append('')

    linhas += ['## Pendências (corrigir antes de publicar)', '']
    if erros:
        linhas += [f'- [ ] **{problema.campo}:** {problema.mensagem}' for problema in erros]
    else:
        linhas.append('- Nenhuma: o pacote passa nas regras do YouTube.')
    linhas.append('')

    linhas += ['## Avisos', '']
    if avisos:
        linhas += [f'- {problema.campo}: {problema.mensagem}' for problema in avisos]
    else:
        linhas.append('- Nenhum.')
    linhas.append('')

    linhas += ['## Passo a passo no YouTube Studio', '']
    linhas.append(
        '- [ ] 1. **Enviar o vídeo**: arraste `video.mp4` para '
        'https://studio.youtube.com e espere o processamento terminar.'
    )
    titulo = metadados.titulo or '_(preencha `titulo.txt`)_'
    linhas.append(
        f'- [ ] 2. **Título**: cole o conteúdo de `titulo.txt` ({len(metadados.titulo)}/100). '
        f'Atual: {titulo}'
    )
    linhas.append(
        '- [ ] 3. **Descrição**: cole o conteúdo de `descricao.txt`; os capítulos já '
        'estão anexados no fim, depois de uma linha em branco.'
    )
    if (pacote / 'thumb.jpg').is_file():
        linhas.append(
            '- [ ] 4. **Thumb**: envie `thumb.jpg` (JPEG 1280x720, abaixo de 2 MB).'
        )
    elif thumb:
        linhas.append(
            f'- [ ] 4. **Thumb**: a imagem escolhida (`{thumb}`) não virou '
            '`thumb.jpg`; corrija a pendência e rode `montar` de novo.'
        )
    else:
        linhas.append(
            f'- [ ] 4. **Thumb**: escolha um arquivo em `{caminhos.thumbs.name}/`, '
            'preencha `thumb` no `-publicacao.json` e rode `montar` de novo.'
        )
    linhas.append(
        f'- [ ] 5. **Playlist**: {"adicione à playlist indicada" if metadados.playlist else "escolha a playlist (ou deixe sem playlist)"}.'
    )
    publico = 'É conteúdo para crianças' if metadados.feito_para_criancas else 'Não é conteúdo para crianças'
    linhas.append(
        f'- [ ] 6. **Público-alvo**: responda "{publico}" e confirme a faixa de idade.'
    )
    if metadados.conteudo_alterado_ou_sintetico is None:
        linhas.append(
            '- [ ] 7. **Conteúdo alterado ou sintético**: preencha '
            '`conteudo_alterado_ou_sintetico` no `-publicacao.json` (true ou false).'
        )
    else:
        resposta = 'Sim' if metadados.conteudo_alterado_ou_sintetico else 'Não'
        linhas.append(
            f'- [ ] 7. **Conteúdo alterado ou sintético**: responda "{resposta}" '
            '(o YouTube pergunta se o vídeo foi alterado ou gerado por IA).'
        )
    if caminhos.srt.is_file():
        linhas.append(
            f'- [ ] 8. **Legenda**: envie `legenda.{metadados.idioma}.srt` '
            f'(idioma {metadados.idioma}).'
        )
    else:
        linhas.append(
            '- [ ] 8. **Legenda**: não há `.srt` no pacote; gere a legenda ou use a '
            'legenda automática do YouTube.'
        )
    linhas.append(
        '- [ ] 9. **Telas finais**: adicione a tela final no Studio (não vem no pacote).'
    )
    if agendar:
        linhas.append(
            f'- [ ] 10. **Visibilidade e agendamento**: agende para {agendar} '
            '(ou publique agora, se preferir).'
        )
    else:
        linhas.append(
            '- [ ] 10. **Visibilidade e agendamento**: escolha público, não listado ou '
            'privado; para agendar, preencha `agendar_para` no `-publicacao.json`.'
        )
    linhas.append('')

    linhas += ['## Falta decidir', '']
    decisoes = []
    if not thumb:
        decisoes.append(
            f'- Escolher a thumb em `{caminhos.thumbs.name}/` e repetir `montar`.'
        )
    if not metadados.playlist:
        decisoes.append('- Definir a playlist (ou publicar sem playlist).')
    if not agendar:
        decisoes.append('- Publicar agora ou agendar; se agendar, preencha `agendar_para`.')
    if not metadados.reels:
        decisoes.append('- Nenhum reel cadastrado; cadastre `reels` se for publicar Shorts.')
    else:
        nomes = ', '.join(reel.titulo or reel.arquivo for reel in metadados.reels)
        decisoes.append(f'- Conferir se os reels serão publicados como Shorts: {nomes}.')
    if metadados.categoria:
        decisoes.append(f'- Confirmar a categoria "{metadados.categoria}" no Studio.')
    decisoes.append('- Revisar os avisos acima e aprovar a publicação.')
    linhas += decisoes
    linhas.append('')
    linhas.append(
        'O comando não publica: sem upload, sem agendamento e sem rede. '
        'A conferência de fatos e o risco jurídico continuam manuais.'
    )
    return '\n'.join(linhas).rstrip() + '\n'
