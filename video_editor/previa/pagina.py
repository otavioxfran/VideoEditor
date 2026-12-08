"""`previa.html`: todas as decisões de uma produção num arquivo local só.

Sem servidor e sem JavaScript obrigatório. Cada item tem número grande, tipo,
texto, motivo, o clipe antes/depois e o que acontece se o criador aprovar. O
botão de copiar a lista é opcional; a página funciona inteira sem ele.
"""
import html
from collections import Counter, defaultdict
from pathlib import Path

ROTULOS = {
    'tropeco': 'Tropeço',
    'sugestao': 'Sugestão editorial',
    'gesto': 'Gesto / frase sem fim',
    'imagem': 'Imagem',
    'card': 'Card',
    'texto': 'Texto animado',
    'zoom': 'Zoom de ênfase',
    'auditoria': 'Alerta da auditoria',
    'cor': 'Cor',
}

_CSS = """
:root { color-scheme: dark; --fundo:#101014; --caixa:#1a1a21; --borda:#2c2c36;
        --texto:#f2f2f5; --fraco:#a1a1aa; --verde:#c6f24e; --amarelo:#f5c451;
        --vermelho:#ef6a5b; }
* { box-sizing: border-box; }
body { margin:0; background:var(--fundo); color:var(--texto);
       font-family: "Segoe UI", system-ui, sans-serif; line-height:1.45; }
header, main { max-width: 980px; margin: 0 auto; padding: 0 20px; }
header { padding-top: 28px; }
h1 { font-size: 1.7rem; margin: 0 0 4px; }
h2 { margin: 32px 0 10px; font-size: 1.25rem; }
p { margin: 6px 0; }
code, pre { background:#0b0b0e; border:1px solid var(--borda); border-radius:8px; }
code { padding: 1px 5px; }
pre { padding: 12px; overflow-x:auto; white-space:pre-wrap; }
table { border-collapse: collapse; width:100%; margin: 8px 0 18px; }
th, td { text-align:left; padding:7px 9px; border-bottom:1px solid var(--borda); }
th { color:var(--fraco); font-weight:600; }
.resumo { background:var(--caixa); border:1px solid var(--borda); border-radius:12px;
          padding:14px 16px; margin:16px 0; }
.item { display:flex; gap:16px; background:var(--caixa); border:1px solid var(--borda);
        border-radius:14px; padding:16px; margin:14px 0; }
.num { font-size:2.7rem; font-weight:800; color:var(--verde); min-width:74px;
       text-align:center; line-height:1; padding-top:4px; }
.corpo { min-width:0; flex:1; }
.tipo { font-size:1.05rem; font-weight:700; }
.selo { display:inline-block; font-size:.78rem; font-weight:700; border-radius:999px;
        padding:2px 9px; margin-left:8px; vertical-align:middle; }
.aplicado { background:#2c3a17; color:var(--verde); }
.sugerido { background:#3a3317; color:var(--amarelo); }
.alerta { background:#3a1f1c; color:var(--vermelho); }
.texto { font-size:1.05rem; margin:8px 0; }
.motivo { color:var(--fraco); }
.meta { color:var(--fraco); font-size:.85rem; }
video { width:100%; max-height:420px; background:#000; border-radius:10px;
        margin-top:10px; border:1px solid var(--borda); }
img.mini { max-width: 260px; max-height:150px; border-radius:8px; margin-top:10px;
           border:1px solid var(--borda); }
.acao { margin-top:10px; padding:9px 11px; border-left:3px solid var(--verde);
        background:#14161a; border-radius:0 8px 8px 0; }
.escolha { margin-top:8px; color:var(--fraco); font-size:.9rem; }
.falta { color:var(--fraco); font-size:.85rem; }
.marcar { display:flex; gap:10px; flex-wrap:wrap; align-items:center; margin-top:8px; }
input[type=text] { flex:1; min-width:220px; padding:7px 9px; border-radius:8px;
                   border:1px solid var(--borda); background:#0b0b0e; color:var(--texto); }
button { padding:7px 12px; border-radius:8px; border:1px solid var(--borda);
         background:#26262f; color:var(--texto); cursor:pointer; }
button:hover { background:#32323d; }
footer { max-width:980px; margin: 28px auto 48px; padding: 0 20px; color:var(--fraco); }
"""

_JS = """
function copiarMarcados() {
  var numeros = Array.from(document.querySelectorAll('input.marcar-item:checked'))
    .map(function (item) { return item.value; });
  var texto = numeros.join(',');
  var campo = document.getElementById('lista-marcados');
  if (campo) { campo.value = texto; campo.select(); }
  if (navigator.clipboard && texto) { navigator.clipboard.writeText(texto); }
}
"""


def _escapar(valor):
    return html.escape(str(valor if valor is not None else ''), quote=True)


def _mmss(segundos):
    valor = float(segundos or 0)
    minutos, resto = divmod(max(0.0, valor), 60)
    return f'{int(minutos)}:{resto:04.1f}'


def _tempo_item(item):
    inicio = item.get('inicio_fonte')
    fim = item.get('fim_fonte')
    if inicio is not None and fim is not None:
        return f'{_mmss(inicio)}–{_mmss(fim)} na gravação'
    final = item.get('final_t')
    if final is not None:
        return f'{_mmss(final)} no vídeo final'
    return 'sem tempo'


def _status(item):
    tipo = item.get('tipo')
    if tipo == 'auditoria':
        return 'alerta', 'alerta — conferir à mão'
    if tipo == 'zoom':
        return 'aplicado', 'já no export — conferir'
    if tipo == 'cor':
        return 'sugerido', 'decisão visual — conferir'
    if item.get('acao_padrao') == 'aplicar':
        return 'aplicado', 'aplicado — desfazer?'
    return 'sugerido', 'sugerido — aplicar?'


def _acao(item):
    tipo = item.get('tipo')
    numero = item.get('n')
    inicio, fim = item.get('inicio_fonte'), item.get('fim_fonte')
    if tipo in ('tropeco', 'sugestao', 'gesto'):
        trecho = f'{_mmss(inicio)}–{_mmss(fim)}' if inicio is not None else 'o trecho'
        if item.get('acao_padrao') == 'aplicar':
            return (f'Se aprovar: o corte de {trecho} continua no vídeo. '
                    f'Para devolver o trecho, use <code>--desfazer {numero}</code>.')
        return (f'Se aprovar (<code>--itens {numero}</code>): corta {trecho} da '
                'gravação e refaz o export.')
    if tipo in ('imagem', 'card'):
        if item.get('acao_padrao') == 'aplicar':
            return (f'Se aprovar: a camada continua no vídeo. '
                    f'Para recusar, use <code>--desfazer {numero}</code>.')
        return (f'Se aprovar (<code>--itens {numero}</code>): a camada entra no plano '
                'de imagens e o vídeo é renderizado de novo.')
    if tipo == 'texto':
        return ('Texto animado já aplicado: confira o resultado; para mudar, ajuste o '
                'SPEC e rode <code>imagens</code> de novo.')
    if tipo == 'zoom':
        return ('O zoom já está no export. Não há desfazer individual: para desligar, '
                'ajuste o SPEC/perfil e rode <code>--refazer exportar</code>.')
    if tipo == 'auditoria':
        return ('Nada é aplicado automaticamente. Marque como revisado e corrija à mão '
                'se for o caso (o item fica registrado nas decisões da prévia).')
    if tipo == 'cor':
        return ('Abra a imagem A/B, decida e registre a escolha; a correção é aplicada '
                'no próximo <code>acabar</code>.')
    return 'Nada automático: apenas confira.'


def _bloco_item(item):
    selo_classe, selo_texto = _status(item)
    clipe = item.get('clipe')
    miniatura = item.get('miniatura')
    if clipe:
        video = (f'<video controls preload="metadata" src="{_escapar(clipe)}"'
                 + (f' poster="{_escapar(miniatura)}"' if miniatura else '')
                 + '></video>')
    elif miniatura:
        video = (f'<img class="mini" src="{_escapar(miniatura)}" '
                 'alt="miniatura do item">')
    else:
        video = '<p class="falta">Sem clipe: a mídia não estava disponível.</p>'
    return f"""
      <article class="item" id="item-{item['n']}">
        <div class="num">{item['n']}</div>
        <div class="corpo">
          <div class="tipo">{_escapar(ROTULOS.get(item.get('tipo'), item.get('tipo')))}
            <span class="selo {selo_classe}">{_escapar(selo_texto)}</span>
          </div>
          <p class="texto">{_escapar(item.get('texto') or '(sem texto)')}</p>
          <p class="motivo">{_escapar(item.get('motivo') or '')}</p>
          <p class="meta">{_escapar(_tempo_item(item))} ·
            fonte: <code>{_escapar(item.get('origem'))}</code></p>
          {video}
          <p class="acao">{_acao(item)}</p>
          <label class="escolha"><input type="checkbox" class="marcar-item"
            value="{item['n']}"> marcar este número</label>
        </div>
      </article>"""


def _comando(spec_path, nome):
    return (f'python cli.py previa aplicar "{spec_path}" --video {nome} '
            f'--itens 1,3,5-8')


def escrever_pagina(destino, dados, *, spec_path='SPEC.json'):
    """Escreve o HTML com todos os itens e devolve o caminho."""
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    valor_videos = dados.get('videos') or []
    videos = list(valor_videos.values()) if isinstance(valor_videos, dict) else list(valor_videos)
    total_por_tipo = Counter()
    por_status = defaultdict(Counter)
    total_itens = 0
    for video in videos:
        for item in video.get('itens') or []:
            total_por_tipo[item.get('tipo')] += 1
            por_status[item.get('tipo')][item.get('acao_padrao')] += 1
            total_itens += 1

    linhas_tabela = []
    for tipo, total in sorted(total_por_tipo.items(),
                              key=lambda par: (-par[1], ROTULOS.get(par[0], par[0]))):
        aplicados = por_status[tipo].get('aplicar', 0)
        sugeridos = por_status[tipo].get('nao_aplicar', 0)
        linhas_tabela.append(
            f'<tr><td>{_escapar(ROTULOS.get(tipo, tipo))}</td>'
            f'<td>{total}</td><td>{aplicados}</td><td>{sugeridos}</td></tr>'
        )
    tabela = ('<table><thead><tr><th>Tipo</th><th>Total</th><th>Já aplicado</th>'
              '<th>Sugerido</th></tr></thead><tbody>'
              + ''.join(linhas_tabela) + '</tbody></table>')

    secoes = []
    for video in videos:
        nome = video.get('nome') or 'vídeo'
        itens = video.get('itens') or []
        fontes = video.get('fontes') or {}
        avisos = ', '.join(f'{chave}: {valor}' for chave, valor in fontes.items()
                           if valor not in ('ok', 'vazio'))
        blocos = ''.join(_bloco_item(item) for item in itens)
        if not blocos:
            blocos = ('<p class="falta">Nenhuma decisão pendente neste vídeo: '
                      'as fontes estão ausentes ou já estão limpas.</p>')
        revisao = video.get('revisao')
        meta = []
        if video.get('job'):
            meta.append(f"job <code>{_escapar(video['job'])}</code>")
        if revisao is not None:
            meta.append(f'revisão {_escapar(revisao)}')
        meta.append(f'{len(itens)} item(ns)')
        secoes.append(f"""
    <section>
      <h2>{_escapar(nome)}</h2>
      <p class="meta">{' · '.join(meta)}</p>
      {f'<p class="falta">Fontes: {_escapar(avisos)}</p>' if avisos else ''}
      <pre>{_escapar(_comando(spec_path, nome))}</pre>
      {blocos}
    </section>""")

    html_texto = f"""<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Prévia única</title>
  <style>{_CSS}</style>
</head>
<body>
<header>
  <h1>Prévia única</h1>
  <p class="meta">Todas as decisões num lugar só. Aprove pelos números; nada é aplicado
     sem o comando de aplicar.</p>
  <div class="resumo">
    <p><strong>{total_itens} item(ns)</strong> em {len(videos)} vídeo(s).</p>
    {tabela}
    <p>Para aplicar as aprovadas (exemplo):</p>
    <pre>{_escapar(_comando(spec_path, videos[0].get('nome') if videos else '<nome>'))}</pre>
    <p class="meta">Use <code>--desfazer 2,4</code> para devolver o que já estava no
       vídeo. Depois de aplicar, o sistema diz quais etapas refazer.</p>
    <div class="marcar">
      <input id="lista-marcados" type="text" placeholder="números marcados aparecem aqui">
      <button type="button" onclick="copiarMarcados()">Copiar números marcados</button>
    </div>
  </div>
</header>
<main>{''.join(secoes)}</main>
<footer>Prévia gerada localmente. Os clipes vêm da gravação original e do vídeo final;
  nada foi publicado.</footer>
<script>{_JS}</script>
</body>
</html>
"""
    destino.write_text(html_texto, encoding='utf-8')
    return destino
