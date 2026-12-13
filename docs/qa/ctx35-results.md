# C1 a C7 — validação operacional do dispatch

Base 75b1e39, Linux e Python 3.14.4. Alterações locais CTX35-04 e CTX35-05. O pacote de teste mantém o número 0.5.0b35 e difere da beta publicada. Para usar o checkout, execute na raiz com `PYTHONPATH=src python -B -m esaa` no ambiente de desenvolvimento. Em um ambiente isolado instalado a partir do wheel novo, use `esaa`.

## Resultado da contraprova

No [ensaio anterior](ctx35-experiment.md), o consumidor literal tentou um claim bloqueado e o conservador perdeu uma oportunidade. Na repetição, ambos aguardaram a dependência de B, reconheceram o claim de A e aceitaram o de B quando A terminou. Dois claims admissíveis em dois, zero tentativas prematuras e nenhuma submissão do exemplo de complete. São consumidores programados e o cenário de dependência é único.

| Critério | Evidência | Resultado |
|---|---|---|
| C1 | test_ctx35_claim.py, test_ctx35_probe.py e test_claim_dependencies.py | Dependência ausente ou pendente e substituição impedem o comando. A liberação altera a decisão. |
| C2 | test_ctx35_admission.py | Runner estrito rejeitado, assinatura repetida na consulta sem consumo do nonce, revisão assinada com decisão explícita. |
| C3 | test_dispatch_next_command.py e test_ctx35_admission.py | Responsável, escopo, limites, critérios e mínimo do hotfix. Exemplo de check recusado. |
| C4 | test_agent_03.py, test_verification_gate.py e test_ctx35_admission.py | Candidato ausente, execução ausente, falha, aprovação e mudança de conteúdo. Executor simulado, sem demonstração de Docker real. |
| C5 | test_ctx35_admission.py e test_ctx35_integrated.py | Evidência do artefato consultada antes da decisão. Separação por runner e assinatura exercitadas em fixtures. |
| C6 | test_ctx35_integrated.py | Fim sem comando após review. Em done só resta relatar problema observado. |
| C7 | test_ctx35_guard.py e test_policy_schema.py | Rejeição após nova sequência, mudança de contrato antes do commit ou alteração da intenção. Cache antigo invalidado. Política inválida preserva consulta e bloqueia escrita. |

## Protocolo de consumo

1. Consultar `dispatch-context ID --actor ACTOR`. Ler `admission.status`, `requirements` e `next_operation`. A ação de estado sozinha não autoriza a execução.
2. Para complete ou review, simular o envelope concreto com `--candidate arquivo.json`. Usar autorização assinada quando exigida. Uma decisão de review precisa ser fornecida pelo revisor. Exemplo de envelope não é evidência.
3. Só executar `next_command_argv` em ready. Para submit, encaminhar em stdin o mesmo JSON avaliado. Preservar o argumento --if-context. Se a revisão ou intenção mudou, consultar de novo. A referência detecta divergência e não substitui autenticação. Comandos legados sem a opção não recebem essa proteção adicional.

## Medições

A primeira suíte detectou uma incompatibilidade de política inválida. Após a correção, a suíte completa com cobertura passou em 1.114 casos, 5 pulados e 1 aviso pré-existente de marcador slow, cobertura 88,85%. A conferência byte a byte dos outputs de implementação confirmou correspondência com o candidato testado. Ruff, Black e mypy passaram. O teste integrado adicional desta tarefa passou separadamente no checkout candidato e em wheel reconstruído em ambiente isolado, com processos novos e um ciclo real em projeto descartável. O teste de B também passou nesse wheel.

Reprodução na raiz do checkout:

```bash
PYTHONPATH=src python -B -m pytest -q -s tests/test_ctx35_*.py
PYTHONPATH=src python -B -m pytest -q --cov=esaa --cov-fail-under=88.07
```

Os ensaios não medem sessões independentes de modelos sem histórico. O fechamento técnico dos critérios não demonstra autonomia generalizada. Falta executar o protocolo da [especificação](../spec/ctx35-dispatch.md) em sessões independentes e registrar resultados por modelo. Sem publicação, atualização global ou alteração de credenciais.
