# Pacote de publicação (`publicacao`)

Depois do `produzir`, o criador só deveria abrir o YouTube Studio, arrastar o vídeo
e colar os campos prontos. O `publicacao` monta **e valida** esse pacote com as
regras públicas do YouTube. Ele **não envia nada**: sem upload, sem agendamento e
sem rede.

```powershell
python cli.py publicacao montar SPEC.json
python cli.py publicacao montar SPEC.json --only meu-video
python cli.py publicacao status SPEC.json
```

O `SPEC.json` é o mesmo do `produzir`: o comando usa o `out`, o `videos[].nome` e,
para cada vídeo, os arquivos que o `produzir` deixou em `<out>`:

| Arquivo lido | Para quê |
|---|---|
| `<nome>-final.mp4` | vídeo do pacote (hardlink ou cópia) |
| `<nome>.srt` | legenda do pacote |
| `<nome>-capitulos.txt` | capítulos anexados ao fim da descrição |
| `<nome>-producao.json` | duração final e alertas da auditoria |
| `<nome>-thumbs/` | onde escolher a thumb |
| `<nome>-publicacao.json` | metadados escritos por você (ou pelo Claude) |

## Metadados (`<nome>-publicacao.json`)

Se o arquivo não existir, o `montar` cria um modelo com campos vazios e avisa.
Preencha e rode de novo. Exemplo completo em
[`examples/publicacao.example.json`](../examples/publicacao.example.json).

```json
{
  "titulo": "Título do vídeo",
  "descricao": "Texto livre da descrição. Os capítulos entram sozinhos no fim.",
  "tags": ["assunto", "dica rápida", "tutorial"],
  "playlist": "Nome da playlist",
  "agendar_para": "2026-12-10T18:00:00-03:00",
  "thumb": "meu-video-thumbs/melhor-01.jpg",
  "idioma": "pt-BR",
  "categoria": "Entretenimento",
  "feito_para_criancas": false,
  "conteudo_alterado_ou_sintetico": true,
  "reels": [
    {
      "arquivo": "C:/Users/User/Videos/Editados/Reels/meu-video-reel-01.mp4",
      "titulo": "O trecho principal",
      "descricao": "Descrição do Short."
    }
  ]
}
```

- `titulo`: 1 a 100 caracteres, sem `<` nem `>`.
- `descricao`: texto livre; o comando **anexa** os capítulos depois de uma linha em
  branco. O limite de 5000 bytes vale para o texto final.
- `tags`: lista; o arquivo `tags.txt` sai separado por vírgulas.
- `playlist`, `categoria`, `feito_para_criancas`, `idioma`: só guiam o checklist.
- `agendar_para`: opcional, data/hora ISO 8601.
- `thumb`: opcional; caminho absoluto, relativo à pasta do
  `-publicacao.json` ou só o nome do arquivo dentro de `<nome>-thumbs/`. Pode ser
  JPG ou PNG: o pacote sempre recebe um `thumb.jpg` recortado/redimensionado para
  1280x720 e abaixo de 2 MB.
- `conteudo_alterado_ou_sintetico`: **obrigatório**; `true` ou `false`.
- `reels`: opcional; cada arquivo precisa existir, ser vertical 9:16, ter até
  3 minutos e título de até 100 caracteres. Os reels não são copiados para o
  pacote (só validados e listados).

Erros de JSON/campos aparecem em português e o vídeo não é montado.

## O que o `montar` gera

`<out>/<nome>-publicar/` com:

- `video.mp4` — hardlink do final (cópia se o sistema não deixar criar o link);
- `legenda.<idioma>.srt` — `legenda.pt-BR.srt` no padrão;
- `thumb.jpg` — JPEG 1280x720 abaixo de 2 MB, quando a thumb foi escolhida;
- `titulo.txt`, `descricao.txt` (com capítulos), `tags.txt`;
- `CHECKLIST.md` — passos no YouTube Studio na ordem dos campos (enviar, título,
  descrição, thumb, playlist, público-alvo, conteúdo alterado, legenda, telas
  finais, visibilidade/agendamento), pendências, avisos e o que falta decidir.

O comando sai com código 1 quando algum vídeo tem erro (e ainda assim grava o que
deu, quando os metadados são válidos), 2 quando o SPEC está errado. Nada é enviado
ao YouTube.

## Validação

Erros (impedem publicar):

- título vazio, com mais de 100 caracteres ou com `<`/`>`;
- descrição final (com capítulos) com mais de 5000 bytes ou com `<`/`>`;
- tags somando mais de 500 caracteres na contagem do YouTube (tag com espaço
  conta as aspas);
- menos de 3 capítulos, primeiro fora de 0:00, capítulo com menos de 10 s,
  fora de ordem ou começando depois do fim;
- vídeo final ausente ou duração diferente de `-producao.json` (tolerância 1 s);
- `conteudo_alterado_ou_sintetico` em branco;
- thumb escolhida mas não encontrada/ilegível, ou pacote que não fecha em JPEG
  1280x720 abaixo de 2 MB;
- reel ausente, não vertical 9:16, com mais de 3 minutos ou título com mais de
  100 caracteres.

Avisos (não impedem):

- auditoria com alertas não revisados no `-producao.json`;
- thumb não escolhida, ou escolhida fora de 1280x720/16:9 (será ajustada);
- legenda `.srt` ausente;
- título que não aparece nas primeiras linhas da descrição (só sugestão);
- `-producao.json` ausente, sem duração registrada ou auditoria não concluída.

## `status`

`python cli.py publicacao status SPEC.json` mostra uma linha por vídeo com
**pronto** ou **falta X** (título, thumb, capítulos etc.). Ele só lê: não cria o
modelo de metadados, não gera o pacote e não muda nenhum arquivo. Os detalhes de
cada erro saem nas linhas abaixo da tabela. É informativo: sai com código 0 mesmo
quando falta algo; use o código do `montar` para saber se o pacote passou.

## Testes

Os testes ficam em `tests/test_publicacao.py` e não chamam FFmpeg: a medição do
vídeo é injetada. A thumb é uma imagem sintética do Pillow.
