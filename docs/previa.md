# Prévia única (VE-T26)

A produção já faz quase tudo sozinha. O que sobra para o criador é um punhado de
decisões espalhadas em arquivos diferentes: tropeços aceitos, sugestões
editoriais, gestos, imagens/cards/textos, zoom de ênfase, alertas da auditoria e
a correção de cor. A **prévia única** junta tudo num HTML local, com um clipe
curto de antes/depois por item, numerado. O criador revisa em poucos minutos e
aprova pelos números.

Nada é aplicado sem um comando explícito.

## Comandos

```bash
python cli.py previa montar SPEC.json [--only nome] [--out pasta] [--sem-clipes]
python cli.py previa aplicar SPEC.json --video nome --itens 1,3,5-8 [--desfazer 2]
```

`montar` lê as fontes de cada vídeo do SPEC e escreve `<out>/previa/previa.html`,
os clipes em `<out>/previa/clipes/` e os dados em `<out>/previa/itens.json`.

`aplicar` lê a mesma pasta. `--itens` aprova (corta/restaura o trecho, aprova a
camada); `--desfazer` devolve um item que já estava aplicado. Os dois aceitam
listas e intervalos (`1,3,5-8`). Aplicar de novo é seguro: cada item é conferido
no estado atual da edição, não no retrato antigo da página.

Na produção, a etapa é opcional e roda no fim, depois da auditoria:

```bash
python cli.py produzir SPEC.json --only nome --ate previa
python cli.py produzir SPEC.json --only nome --refazer previa
```

Sem `--ate previa`/`--refazer previa` a prévia não é montada (os clipes custam
tempo); o resto da produção não muda.

Depois de aplicar, o comando imprime as etapas que precisam rodar de novo:

- corte/restauração: `exportar acabar imagens auditar previa`;
- só imagem: `imagens auditar previa`.

## O que entra na página

Cada fonte é **opcional**. Se o arquivo não existe, a prévia segue sem ele e a
página mostra o diagnóstico (por exemplo `gestos: ausente`).

| Fonte | Arquivo | Como aparece |
|---|---|---|
| Tropeços | `jobs/<id>/editorial/tropecos.json` | só os aceitos pela verificação; se o trecho já saiu do vídeo, vira "aplicado — desfazer?" |
| Sugestões | `jobs/<id>/editorial/sugestoes.json` | "sugerido — aplicar?" |
| Gestos | `jobs/<id>/editorial/gestos.json` | opcional (VE-T25); "sugerido — aplicar?" |
| Imagens/cards/textos | `<out>/<nome>-imagens.json` | aplicadas viram "desfazer?"; `para_revisar` e `descartadas`, "aplicar?" |
| Zoom de ênfase | `export.json` (`zoom_enfase.momentos`) | "já no export — conferir" |
| Auditoria | `<out>/auditoria/<nome>-auditoria.json` | só `confirmado` e `incerto`; "conferir à mão" |
| Cor | `python cli.py cor-previa` | quando o SPEC tem `cor: auto`; imagem A/B |

Sugestões e gestos cujo trecho já está fora dos keeps atuais (o criador já
cortou à mão) são ignorados, como pede a revisão. Tropeços aceitos que já estão
fora dos keeps aparecem para poder desfazer.

### Item normalizado

`coleta.py` devolve:

```json
{
  "n": 3,
  "tipo": "sugestao",
  "origem": "editorial/sugestoes.json",
  "inicio_fonte": 12.4,
  "fim_fonte": 18.9,
  "final_t": 9.7,
  "texto": "exemplo de fala",
  "motivo": "motivo curto da sugestão",
  "acao_padrao": "nao_aplicar",
  "dados": {}
}
```

- `inicio_fonte`/`fim_fonte`: tempo da gravação original (cortes);
- `final_t`: tempo no vídeo final (camadas, zoom, auditoria);
- `acao_padrao`: `aplicar` quando já está no vídeo, `nao_aplicar` quando ainda é
  sugestão;
- `dados`: o item original, para o plano e para o comando de aplicar.

A numeração é cronológica e estável para as mesmas fontes: montar duas vezes
produz os mesmos números.

## Clipes

`clipes.py` usa o mesmo método que a revisão manual: recorta a gravação original
com `trim` e junta com `concat` no FFmpeg.

- antes = keeps atuais; depois = keeps com a mudança (corte ou devolução);
- 2 s de contexto de cada lado da mudança;
- faixa de título `#n tipo (duração)`;
- NVENC quando existe, `-cq 28`; sem NVENC cai para `libx264 -crf 28`;
- áudio AAC 48 kHz.

Para imagem/card/texto/zoom o clipe sai do **vídeo final** (é onde a camada
existe), com a miniatura da imagem quando houver. Se o final ou a gravação não
estiverem disponíveis, o item fica sem clipe; a página avisa e o resto continua.

Testar o comando do FFmpeg não renderiza nada; o teste `slow`
`test_renderiza_um_clipe_pequeno_de_verdade` gera um vídeo sintético de 4 s.

## Aplicar

- Cortes/restaurações: `editing.mutate` com `expected_revision`, `action`,
  `start`, `end` e um `label` que identifica o item da prévia.
- Imagens/cards: o plano `<nome>-imagens.json` recebe a decisão em `decisoes`,
  o item é movido entre `aplicadas`, `para_revisar` e `descartadas` e a camada
  entra/sai de `overlays`/`banners`. Quando o item veio do painel de imagens, o
  status também é sincronizado em `finishing/suggestions.json`.
- Auditoria, zoom e cor: ficam registrados em `<out>/previa/decisoes.json` (não
  existe correção automática para eles hoje).

A página não precisa de servidor nem de JavaScript. O botão de copiar os números
marcados é opcional.

## Limitações

- A decisão de imagem é registrada no plano; o vídeo com a camada só é
  renderizado quando a etapa `imagens` roda de novo.
- Zoom de ênfase não tem desfazer individual: desligue no SPEC/perfil e refaça
  `exportar`.
- A auditoria só oferece itens com JSON da VE-T20. Produções antigas, que só têm
  o `.md`, aparecem como `auditoria: ausente` e não inventam alertas.
