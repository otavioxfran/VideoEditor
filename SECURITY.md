# Segurança

O VideoEditor roda no seu computador e só aceita conexões locais (`127.0.0.1`/`localhost`).
Ele lê seus vídeos originais sem alterá-los e grava tudo o que gera na pasta `jobs/`.

## O que sai do seu computador

Nada, por padrão. Áudio e vídeo nunca são enviados. Só usam a rede os recursos opcionais que
você mesmo liga ou chama:

- **Assistência editorial:** o texto da transcrição (e o seu `PERSONA.md`, se existir) vai para
  o serviço que você configurou, OpenCode ou Google Gemini.
- **`reels-contexto` e `"busca"` nos reels:** só os termos da busca vão para Pexels, Wikimedia
  Commons ou Serper.
- **`analytics`:** consultas somente leitura ao YouTube sobre o seu próprio canal.
- **Modelos de transcrição:** baixados do Hugging Face no primeiro uso.

As chaves e os tokens ficam em `.env`, `tokens/` e `config/*.local.json`, que não vão para o Git.

## Como relatar uma vulnerabilidade

Não abra uma issue pública. Use o botão **Report a vulnerability** na aba
[Security](../../security/advisories/new) deste repositório (aviso privado do GitHub).

Inclua o que você encontrou, como reproduzir e o impacto. A resposta inicial vem em até
7 dias. Como é um projeto mantido por uma pessoa, a correção pode levar mais tempo; você
será avisado(a) antes da divulgação.

## Versões com suporte

Só a versão mais recente da branch `main` recebe correções.
