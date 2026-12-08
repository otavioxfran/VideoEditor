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
      "whoosh": true,
      "zoom_enfase": false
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
- `zoom_enfase` (padrão `false`): liga o zoom de ênfase só neste vídeo. Desligado,
  o export mantém apenas o zoom de emenda que já existe. A configuração do export
  (perfil do canal, chave `zoom_enfase`) também pode ligar; o SPEC só liga.
- `cartao`: cartão global do acabamento (pode ser relativo ao SPEC).
- `jobs`, `out`: pastas; caminhos relativos são resolvidos a partir do SPEC.

Os campos antigos `imagens`, `imagens_biblioteca_web`, `imagens_som`, `sons`,
`texto_animado` e `fontes_roteiro` ainda são aceitos e ignorados.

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

## Zoom de ênfase

Além do zoom de emenda (100%/110% nos cortes de pausa), o export pode apertar o
enquadramento na frase forte e voltar logo depois. Ele entra **desligado por
padrão**: ligue por vídeo com `"zoom_enfase": true` no SPEC ou na configuração do
export (perfil do canal, chave `zoom_enfase`), para comparar com e sem.

As regras são gerais, sobre as palavras da gravação (`editorial/verbatim.json`
quando existe; senão `transcript.json`):

- frase curta (até 7 palavras) depois de uma pausa de pelo menos 0,5 s, terminando
  em `!` ou `?`;
- frase logo depois de um riso (`[laughter]`, `[risos]` ou evento de riso);
- número forte (porcentagem, dinheiro, "mil", "milhões", "bilhões") numa frase curta;
- palavrão ou intensificador de punchline (lista pequena e configurável, em PT-BR);
- pergunta retórica de até 5 palavras.

O zoom dura a frase (mínimo 1,2 s, máximo 4 s), usa nível 1,12 — e 1,25 só para
riso e palavrão. No máximo 2 zooms por minuto, nunca a menos de 6 s um do outro.
Só entra em cena de câmera; em cena de tela (`tela`) nada muda. O zoom de ênfase se
soma ao de emenda e para em `MAX_SCALE` (1,25), com a mesma âncora de rosto. Ele
também não começa nem termina a menos de `MIN_HOLD` (2 s) de outra troca de
enquadramento.

No vídeo, só a imagem é dividida nos pontos de troca: o áudio do trecho mantido
continua inteiro, sem emenda nova. Sem troca interna, o filtro gerado é exatamente
o mesmo de antes. A prévia do navegador recebe as mesmas trocas por keep. O
relatório `<nome>-producao.md` lista quantos zooms entraram, em que tempo do final
e por qual motivo.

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
