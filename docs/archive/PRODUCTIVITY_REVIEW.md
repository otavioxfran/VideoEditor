# Começar a usar o editor automático

Não é necessário ter uma edição manual anterior ou um vídeo de referência.
Para uma gravação nova, marque **Gerar edição experimental com cortes locais**
no Studio e clique em **Editar automaticamente**. A execução entrega MP4 e SRT.

No editor, **Sua edição pronta** reproduz o MP4 exportado com o áudio final.
**Conferir cortes** abre a revisão das decisões aplicadas. Cada decisão tem
**Ver emenda no MP4**, com dois segundos de contexto antes da emenda.
**Comparar com o original** leva ao player da gravação. **Restaurar** mantém o
conteúdo de volta na edição; depois use **Exportar MP4 + SRT** para gerar o
arquivo atualizado. A reprodução anterior recebe um aviso enquanto está desatualizada.

## Medição opcional

**Meu ganho de tempo** permite iniciar, pausar, retomar e concluir uma medição.
O cronômetro inclui assistir, revisar e corrigir; pause durante interrupções.
Ele continua em outras abas e depois de recarregar, até ser pausado ou concluído.

O tempo manual é opcional e deve ser para a mesma gravação. Pode ser uma estimativa
ou um tempo manual que a pessoa efetivamente mediu. Sem esse número, o sistema
registra o esforço de revisão e mostra **Economia ainda não medida**. Com ele,
compara o tempo informado com o cronômetro, inclusive quando o resultado é mais
trabalho. O tempo de preparação e renderização não compõe essa comparação.

Cada sessão preserva sua versão inicial de MP4, política, relatório e intervalos.
Os contadores distinguem cortes ainda removidos, parcialmente restaurados e
restaurados integralmente usando limites em frames. Não são notas de qualidade.
Ao concluir, congela os resultados; novas alterações não reescrevem a sessão.

As sessões ficam em `productivity.json`, com role `self_reported_timing`, e não
escrevem avaliações humanas nem liberam classes de corte. Não são benchmarks
controlados. A pessoa continua responsável pelo formulário de naturalidade.

Interface: `GET /api/jobs/{id}/productivity` consulta sem gravar;
`POST /api/jobs/{id}/productivity` recebe `action` (`start`, `pause`, `resume`,
`finish`) e `expected_revision`. Transições de uma sessão existente exigem seu
`session_id` e `expected_session_revision`. Ao iniciar, `manual_minutes` é
opcional e `manual_basis` usa `estimated` ou `measured` (padrão `estimated`).
Uma medição só começa com análise vigente e MP4 atual concluído; correções são
permitidas durante a sessão. Versões desatualizadas em outra aba são rejeitadas.

## Estilo e próximos ganhos

O estilo inicial vem de `PERSONA.md`, que já descreve humor seco e pausas
intencionais. O fluxo automático atual faz limpeza; ainda não aplica zooms, memes
ou sons criativos. Sugestões criativas dependerão de uma próxima etapa própria,
sem exigir uma edição sua anterior e sem confundir regras com entendimento de humor.
