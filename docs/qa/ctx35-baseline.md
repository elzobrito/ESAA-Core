# Quanto o contexto permite decidir na beta 35?

Referência 75b1e39, Linux, CLI esaa 0.5.0b35. A pergunta é se um consumidor novo consegue identificar a operação admissível sem reler a implementação ou adivinhar fatos. Uma transição prevista pela máquina de estados pode estar bloqueada na admissão.

## Contraprova em workspace público

Em diretório temporário novo, usar esaa com --root apontando para ele e --runner codex. Fazer bootstrap --profile public, init e task create de A e B, ambas impl, com títulos iguais aos IDs, A com --output src/a, B com --depends-on A. Capturar dispatch-context B e testar o claim com --dry-run. Para cada comando sugerido, manter argumentos, raiz e runner e usar o mesmo executável esaa que fez a consulta. O prefixo sugerido foi avaliado separadamente. Observar A em cada estado. Fazer claim real de A por agent-impl, completar com check de fixture e atualização de src/a para x, revisar explicitamente como agent-qa e aprovar. Consultar e testar B outra vez.

| Consulta | Proposta | Resultado ou limite |
|---|---|---|
| B com A em todo | claim | DEPENDENCY_NOT_DONE |
| A em todo | claim | dry_run aceito |
| A em execução | complete | ready_to_submit falso. Com check de exemplo e lista vazia de arquivos o dry-run passou. Isso não demonstra entrega nem teste real. |
| A em revisão | decisão explícita | Sem comando. Opções approve e request_changes. |
| A concluída | none | Sem comando. |
| B com A concluída | claim | dry_run aceito |

Comparando os objetos JSON de B, apenas last_event_seq mudou. O número indica uma revisão diferente, mas não informa o que mudou em A. É impossível justificar as duas decisões apenas por esses campos. Não houve escrita por dry-run.

## Identidade e ambiente

No workspace inscrito do ESAA-Core, durante CTX35-01, o claim sugerido para CTX35-02 foi recusado por dependência em andamento. O complete de CTX35-01 sem autorização em dry-run retornou ACTOR_AUTH_FAILED. O contexto listou verification.checks como entrada ausente, sem mencionar assinatura. O actor aparecia no comando, mas não no objeto task.assigned_to. A invocação python -m esaa --version retornou b34 e esaa --version b35. O prefixo da sugestão pode trocar o runtime. Não se alteraram instalações ou chaves.

## Causas e alcance

Em src/esaa/dispatch.py, build_minimal_context deriva expected_action do status e _next_action constrói exemplos. A consulta em src/esaa/task_admin.py dispõe do roadmap. O teste de dependências e supersedência em src/esaa/claim_admission.py ocorre na submissão. A assinatura é exigida em src/esaa/identity.py. A construção do exemplo não agrega essas decisões. O mínimo de checks não comprova seu conteúdo. Não basta tornar o JSON maior.

O experimento não mede desempenho humano ou de modelos. Permanecem sem demonstração nesta amostra a cobertura de aliases, mudanças concorrentes, hotfixes, plugins e verificação externa real.
