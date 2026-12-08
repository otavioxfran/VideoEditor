# Sugestões editoriais por assinatura (`cli.py editorial`)

Compara a fala transcrita com o roteiro planejado e aponta **ideia repetida**,
**digressão** e **fala fora do roteiro**. É sempre sugestão: o comando nunca altera
`edit.json` e nunca aplica corte. Humor, punchline, callback, exemplo concreto e dado
que sustenta o argumento são conteúdo e ficam de fora das sugestões.

O texto é enviado ao `opencode-cli` do app desktop do OpenCode, usando a assinatura
já conectada no PC. Não há chave de API, cobrança por token nem chamada de rede feita
pelo VideoEditor: o processo filho usa um agente sem nenhuma ferramenta
(`permission: {"*": "deny"}`) e uma pasta de trabalho temporária própria.

## Uso

```bat
python cli.py editorial JOB_ID
python cli.py editorial JOB_ID --roteiro caminho/do/roteiro.json
python cli.py editorial JOB_ID --roteiro roteiro.txt --refazer
```

- `JOB_ID` precisa estar preparado (`transcript.json` e `media.duration`).
- `--roteiro` é opcional. Sem ele o comando acha ideia repetida e digressão; com ele
  também aponta o que foi falado fora do planejado (e não é humor) e tópico planejado
  falado duas vezes.
- `--refazer` ignora o cache e chama o OpenCode de novo.
- A saída fica em `jobs/<id>/editorial/sugestoes.json`. O comando imprime um resumo em
  português e o caminho do arquivo.

## Formato do roteiro

Texto puro: uma linha não vazia por tópico.

```
Gancho: a pergunta que abre o vídeo
Miolo: a tese e o dado que sustenta
Fechamento: o callback
```

JSON do Creator OS, de forma tolerante:

```json
["Gancho", "Miolo", "Fechamento"]

[
  {"titulo": "Gancho", "texto": "a pergunta que abre o vídeo"},
  {"titulo": "Miolo", "texto": "a tese e o dado"}
]

{
  "blocos": [
    {"titulo": "Gancho", "texto": "a pergunta que abre o vídeo"},
    {"titulo": "Miolo", "texto": "a tese e o dado"}
  ]
}
```

Também são aceitos `topicos`, `topics`, `itens`, `roteiro` e `script` no lugar de
`blocos`. Objetos com `titulo`/`texto` viram `Título: texto`.

## Saída

```json
{
  "schema": 1,
  "version": 1,
  "state": "complete",
  "transcript_hash": "...",
  "roteiro_hash": "...",
  "modelo": "opencode-go/deepseek-v4.1-flash",
  "sugestoes": [
    {
      "inicio": 12.34,
      "fim": 18.9,
      "tipo": "ideia_repetida",
      "texto": "trecho falado",
      "motivo": "por que pesa no vídeo",
      "confianca": 0.82
    }
  ]
}
```

- `inicio`/`fim` são tempos da **gravação**, não do vídeo editado.
- O corte começa logo antes da primeira palavra removida e termina antes da próxima
  frase mantida. O modelo só escolhe ids de segmentos; os tempos vêm sempre das
  palavras de `transcript.json`, então nenhuma sugestão atravessa uma palavra.
- Itens marcados como humor são descartados; `fora_do_roteiro` só existe quando há
  roteiro.
- Sugestões sobrepostas ficam com a mais confiável e o total nunca passa de 30% do
  vídeo. Cada sugestão é limitada a 40 segmentos e 180 s.
- O arquivo é só leitura para o editor: aplicar um corte continua sendo decisão humana
  no Studio.

## Cache e provedor

O cache fica em `jobs/<id>/editorial/sugestoes/cache/<hash>.json`, com o hash da
transcrição + roteiro + modelo (e do provedor). Rodar o mesmo comando de novo não gasta
assinatura; `--refazer` força uma nova análise.

A escolha do provedor segue esta ordem:

1. `VIDEO_EDITOR_EDITORIAL=opencode` ou `VIDEO_EDITOR_EDITORIAL=gemini-free`;
2. o campo `provider` do `config/editorial_provider.local.json`;
3. sem o campo `provider`, o padrão novo é `opencode`.

Sem arquivo de configuração, o comando falha com uma mensagem clara em vez de adivinhar
uma chave no ambiente. O Gemini gratuito antigo continua disponível quando a
configuração o nomeia explicitamente; ele nunca é acionado por engano a partir do
OpenCode.

## Erros comuns

| Situação | Mensagem / o que fazer |
| --- | --- |
| Executável ausente | Instale o app OpenCode, abra uma vez para baixar o CLI e tente de novo |
| Limite da assinatura | A mensagem diz em quanto tempo o limite volta; espere e repita |
| Tempo esgotado | O padrão é 300 s; tente de novo ou rode com um trecho menor |
| Resposta inválida | Nada é gravado no lugar da edição; rode `--refazer` |
| Roteiro sem tópicos | Use texto, lista de strings ou objetos com `titulo`/`texto` |

O prompt nunca aparece em log nem na mensagem de erro. O processo filho não recebe
`VIDEO_EDITOR_*`, chaves, tokens, senhas ou credenciais do ambiente.

## Código e testes

- `video_editor/editorial/opencode_cli.py` — executável mais novo, stdin, eventos JSON
  por linha, erros em português e ambiente limpo.
- `video_editor/editorial/llm_client.py` — escolha de provedor e fallback manual.
- `video_editor/editorial/sugestoes.py` — roteiro, prompt, validação, cache e saída.
- `tests/test_editorial_opencode.py` e `tests/test_editorial_sugestoes.py` — usam um
  executor de processo falso; não chamam rede nem o OpenCode de verdade.
