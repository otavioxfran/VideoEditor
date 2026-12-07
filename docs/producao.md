# Produção de ponta a ponta (`produzir`)

O criador só grava e posta. O `produzir` junta, num comando retomável, o que antes
era feito à mão:

```
process --automatic → tropecos --aplicar → export → acabar → imagens → auditar → thumbs frames
```

Nada é publicado: sem YouTube, sem ReelFarm e sem rede (a rede só é usada se
`imagens_biblioteca_web` estiver `true` no SPEC).

## Uso

```powershell
python cli.py produzir SPEC.json
python cli.py produzir SPEC.json --only namorada-ia
python cli.py produzir SPEC.json --out C:\saida --ate exportar
python cli.py produzir SPEC.json --refazer exportar acabar
python cli.py produzir SPEC.json --sem-tropecos
python cli.py produzir SPEC.json --jobs-dir C:\Dev\video-editor\jobs
```

- `--only NOME ...` produz só esses vídeos do SPEC.
- `--out PASTA` vence o `out` do SPEC; o padrão é `~/Videos/Editados/v2`.
- `--ate ETAPA` para depois daquela etapa (`processar`, `tropecos`, `exportar`,
  `acabar`, `imagens`, `auditar`, `thumbs`).
- `--refazer ETAPA ...` força as etapas indicadas mesmo que já estejam concluídas.
  `--refazer acabar` força também `imagens`, porque o final novo não tem camadas.
- `--sem-tropecos` não planeja nem aplica cortes de tropeços.
- `--jobs-dir DIR` vence o `jobs` do SPEC.

## SPEC

```json
{
  "jobs": "C:/Dev/video-editor/jobs",
  "out": "C:/Users/User/Videos/Editados/v2",
  "cartao": "C:/Dev/video-editor/private/fase1/card.mov",
  "videos": [
    {
      "nome": "namorada-ia",
      "video": "C:/Gravacoes/bruto.mp4",
      "job": null,
      "camera": null,
      "gancho": [[797.15, 802.10]],
      "desespelhar": [],
      "capitulos": [{"t": 0.0, "titulo": "Introdução"}],
      "whoosh": true,
      "imagens": "auto",
      "imagens_biblioteca_web": false,
      "imagens_som": false
    }
  ]
}
```

- `nome`: id de saída (`<out>/<nome>-final.mp4`). Use letras, números, `_` e `-`.
- `video` **ou** `job` (exatamente um): uma gravação nova, que será preparada e
  editada automaticamente, ou um job que já existe em `jobs/`.
- `camera`: gravação da câmera, usada só nas thumbs. Sem ela, as thumbs saem do
  próprio final.
- `gancho`, `desespelhar` e `capitulos`: tempos no **bruto**, iguais aos do
  `acabar`. `gancho`/`desespelhar` são listas `[início, fim]`.
- `whoosh` (padrão `true`): whoosh nas trocas de cena do acabamento.
- `imagens` (padrão `"auto"`): controla a etapa de sobreposição de imagens no final:
  - `"auto"`: aceita sugestões de menções da biblioteca (até 1 a cada 45 s, máximo
    8 por vídeo, sem repetir o mesmo termo em menos de 90 s; prioriza maior
    confiança/score ou as primeiras ocorrências).
  - `"revisar"`: gera as sugestões e deixa a etapa `pendente` até você aprovar
    no painel; quando já houver decisões (`suggest.decide`), aplica só as aceitas.
  - `"nao"`: pula a etapa.
- `imagens_biblioteca_web` (padrão `false`): quando `true`, expande a biblioteca
  local buscando imagens livres via `expand_library=True`.
- `imagens_som` (padrão `false`): por padrão as imagens entram silenciosas
  (`sound: "none"`); com `true`, usa o efeito padrão de `finishing/sound.default_sound`.
- `cartao`: cartão global do acabamento (pode ser relativo ao SPEC).
- `jobs`, `out`: pastas; caminhos relativos são resolvidos a partir do SPEC.

Erros de SPEC (campo desconhecido, tempos invertidos, `video` e `job` juntos etc.)
aparecem em português e o comando sai com código 2 sem produzir nada.

## Etapas

1. **processar**: cria o job e roda o caminho do `process --automatic` (sem abrir
   navegador nem servidor). É pulada quando o `job` veio no SPEC.
2. **tropecos**: executa `tropecos.cli.executar(..., aplicar=True)`. Pulável com
   `--sem-tropecos`.
3. **exportar**: exporta a revisão atual. Reaproveita um export **completo** dessa
   revisão quando ele já existe (e é o mais recente, como o `acabar` escolhe).
4. **acabar**: gera um SPEC de acabamento temporário a partir do SPEC de produção
   e chama `acabamento.cli.run` (`<nome>-final.mp4`, `.srt`, `-capitulos.txt`).
5. **imagens**: aplica sobreposições e banners sobre `<nome>-final.mp4` (já com
   gancho na frente e trechos desespelhados). Roda `suggest.suggest` no export,
   desloca os tempos pelo offset do gancho calculado por `auditoria/resolver`,
   monta um plano sem `cards` e com `music: "none"`, renderiza e substitui o final
   de forma atômica, gravando `<nome>-imagens.json`. Sem nenhuma sugestão escolhida,
   não toca no final. Guarda as assinaturas antes e depois das camadas para nunca
   reaplicar duas vezes no mesmo final.
6. **auditar**: roda a auditoria completa no final e grava o relatório em
   `<out>/auditoria/`.
7. **thumbs**: extrai e pontua os quadros da câmera (se houver) ou do final em
   `<out>/<nome>-thumbs/`.

Cada etapa é medida com `observabilidade.etapa(...)`; o `metricas.jsonl` fica na
pasta de saída.

## Retomada

O estado fica em `<out>/<nome>-producao.json`: status, duração, revisão do
`edit.json`, caminhos dos artefatos e a assinatura das entradas (hash do trecho do
SPEC daquele vídeo + tamanho/mtime dos arquivos). Na segunda execução:

- etapa concluída com a mesma assinatura é pulada (e aparece como `pulado`);
- uma revisão nova do `edit.json` invalida `exportar` em diante;
- mudar o SPEC daquele vídeo invalida as etapas cuja entrada mudou;
- `--refazer` força a etapa (`--refazer acabar` inclui `imagens`); `--ate` limita o trabalho.

Se uma etapa falhar, o erro fica gravado no estado, aquele vídeo para e os outros
continuam; o código de saída é 1 no fim.

## GPU e paralelismo

`processar`, `tropecos` e `exportar` usam GPU e rodam um vídeo por vez, segurando
`jobs.runtime_lock()` como o `process` faz. Só `acabar`, `imagens`, `auditar` e `thumbs` podem
rodar em paralelo entre vídeos, no máximo dois. O modelo Whisper é liberado ao sair
das etapas que o usam.

## Saída e relatório

Além do final, legendas, capítulos, plano de imagens (`<nome>-imagens.json`), auditoria e thumbs, o comando grava
`<out>/<nome>-producao.md` com:

- tabela de etapas (status e tempo);
- duração final e loudness (quando o acabamento informa);
- imagens colocadas (tempo no final, termo, arquivo, licença/crédito) e aviso de crédito quando `imagens_biblioteca_web` baixar imagem nova;
- contagem de alertas da auditoria por tipo;
- seção **Falta você**: aprovar imagens no painel (quando `imagens: "revisar"` estiver pendente), revisar os alertas, escolher a thumb e aprovar a
  publicação (o comando não publica).

No terminal sai um resumo curto por vídeo e o caminho do relatório.
