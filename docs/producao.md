# Produção de ponta a ponta (`produzir`)

O criador só grava e posta. O `produzir` junta, num comando retomável, o que antes
era feito à mão:

```
process --automatic → tropecos --aplicar → export → acabar → auditar → thumbs frames
```

Nada é publicado: sem YouTube, sem ReelFarm e sem rede. Imagens, cards e textos são feitos
à mão no CapCut (a etapa `imagens` saiu em dez/2026).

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
  `acabar`, `auditar`, `thumbs`).
- `--refazer ETAPA ...` força as etapas indicadas mesmo que já estejam concluídas.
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
      "whoosh": true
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
- `cartao`: cartão global do acabamento (pode ser relativo ao SPEC).
- `jobs`, `out`: pastas; caminhos relativos são resolvidos a partir do SPEC.

Os campos antigos `imagens`, `imagens_biblioteca_web`, `imagens_som`, `sons`,
`texto_animado`, `fontes_roteiro`, `zoom_enfase` e `cor` ainda são aceitos e
ignorados (imagens, textos, zoom de ênfase e cor agora são feitos à mão no CapCut).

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
5. **auditar**: roda a auditoria completa no final e grava o relatório em
   `<out>/auditoria/`.
6. **thumbs**: extrai e pontua os quadros da câmera (se houver) ou do final em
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
- `--refazer` força a etapa; `--ate` limita o trabalho.

Se uma etapa falhar, o erro fica gravado no estado, aquele vídeo para e os outros
continuam; o código de saída é 1 no fim.

## GPU e paralelismo

`processar`, `tropecos` e `exportar` usam GPU e rodam um vídeo por vez, segurando
`jobs.runtime_lock()` como o `process` faz. Só `acabar`, `auditar` e `thumbs` podem
rodar em paralelo entre vídeos, no máximo dois. O modelo Whisper é liberado ao sair
das etapas que o usam.

## Saída e relatório

Além do final, legendas, capítulos, auditoria e thumbs, o comando grava
`<out>/<nome>-producao.md` com:

- tabela de etapas (status e tempo);
- duração final e loudness (quando o acabamento informa);
- contagem de alertas da auditoria por tipo;
- seção **Falta você**: revisar os alertas, escolher a thumb e aprovar a
  publicação (o comando não publica).

No terminal sai um resumo curto por vídeo e o caminho do relatório.
