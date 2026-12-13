# Revalidação das pendências de auditoria de identidade

Data: 2026-11-18. Revisão de código: `0a276daa1449da9d33668d995b17f04d3a93597d`.
O hotfix editorial local do guia de backup não mudou os módulos de identidade testados.

| Registro | Estado da evidência | Condição para encerrar |
| --- | --- | --- |
| `ISS-ESAA-CLOSE-INDEPENDENT-REVIEW-20261026` | A [reconciliação de outubro](closeout-20261026/issue-reconciliation.json) registra revisões QA dos hotfixes e o bloqueio da avaliação automática. A revisão operacional posterior aprovou a ativação, com dispensa expressa das pré-condições pelo proprietário. | Registrar um parecer independente que identifique a revisão avaliada, o escopo, os resultados e os limites. Se houver evidência substituta, registrar a decisão autorizada e a cobertura que ela oferece. |
| `ISSUE-ESAA-ACTOR-SECURITY-SCAN-STORAGE-001` | O [último status registrado](actor-registration/security-scan-recovery/scan-status-final.json) é `BLOCKED_STORAGE`, sem relatório e sem cobertura do diff posterior. As consultas atuais de contexto e relatório no Codex Security exigem o chat que iniciou o scan. O estado atual do scan permanece sem confirmação aqui. | Confirmar, no chat de origem, a situação e a disponibilidade do relatório. Distinguir a recuperação do artefato histórico de qualquer avaliação da revisão atual. |

A [base histórica do scan](actor-registration/security-scan-recovery/baseline-and-scan-id.json) aponta para `6122d59b13569976d5537399c7ded532efa75cb4`. Em relação a essa base, mudaram `actor_admin.py`, `identity.py`, `identity_history.py`, `trust_enrollment.py` e `trust_root.py`. Um relatório do snapshot antigo não comprova cobertura desses bytes atuais.

A [evidência de ativação](identity-activation.md#8-fechamento-da-ativação-em-2026-11-13) registra bootstrap no evento 2479 e revisão aprovada no 2487. A dispensa autorizou a ativação com os registros em aberto. As duas issues continuam abertas. Este relatório registra validação local, sem emitir parecer de segurança ou declarar o scan concluído.

Foram executadas seis suítes existentes de identidade, autorização, replay assinado e trust root em fixtures descartáveis. Resultado: **101 testes passaram em 58,41 s**.

```bash
PYTHONPATH=src:. python -B -m pytest -q tests/test_canonical_identity.py tests/test_signed_replay.py tests/test_trust_rollback.py tests/test_closeout_alias.py tests/test_closeout_trust.py tests/test_closeout_authorization.py
```
