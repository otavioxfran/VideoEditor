# Capítulos do YouTube (`cli.py capitulos`)

As marcas de capítulos costumam ser anotadas no tempo do vídeo **bruto** (onde a transcrição vive), mas a descrição do YouTube precisa dos tempos do vídeo **exportado**, após os cortes.

## Como usar

Crie um arquivo JSON (`marcas.json`) com uma lista de objetos `{ "t": segundos_no_bruto, "titulo": "..." }`:

```json
[
  {"t": 0, "titulo": "Quem paga a conta"},
  {"t": 95, "titulo": "O que mudou nos cortes"},
  {"t": 3823, "titulo": "Conclusão"}
]
```

Rode o comando informando o `JOB_ID` e o arquivo de marcas (opcionalmente conferindo a revisão atual com `--revision N`):

```bash
python cli.py capitulos JOB_ID marcas.json --revision 3
```

Saída pronta para colar na descrição do YouTube (por exemplo, após cortes de 12 s antes do segundo capítulo e 100 s antes do terceiro):

```text
0:00 Quem paga a conta
1:23 O que mudou nos cortes
1:02:03 Conclusão
```

## Regras aplicadas

- Se uma marca cair dentro de um corte, o timestamp é ajustado para o começo do próximo trecho mantido.
- Se o primeiro capítulo convertido não começar em `0:00`, ele é ajustado para `0:00` com um aviso no `stderr`.
- O comando sai com código `1` se não cumprir as regras do YouTube: pelo menos 3 capítulos, duração mínima de 10 s em cada capítulo, títulos não vazios e tempos em ordem crescente.
