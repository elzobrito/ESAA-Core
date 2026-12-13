# CAP36 — Descoberta de capacidades efetivas

Use a CLI do checkout com PYTHONPATH=src. A distribuição 0.5.0b36 anterior à mudança oferece somente o inventário geral.

```sh
python -m esaa --root "$ROOT" --runner codex capabilities
python -m esaa --root "$ROOT" --runner codex capabilities --actor agent-impl
python -m esaa --root "$ROOT" --runner codex capabilities --actor agent-impl --task-id T-1
python -m esaa --root "$ROOT" --runner codex capabilities --actor agent-impl --task-id T-1 --operation complete --candidate entrega.json --authorization autorizacao.json
python -m esaa --root "$ROOT" --runner codex capabilities --actor agent-qa --task-id T-1 --operation review
python -m esaa --root "$ROOT" --runner codex capabilities --actor agent-impl --operation "task release"
```

A consulta sem ator mantém authorization=unknown. O campo installed descreve o runtime. status=available indica que foi possível ler o projeto. Para tomar uma decisão, exigir can_execute=true e authorization=allowed na operação solicitada. A saída zero do processo indica que a consulta foi atendida, inclusive quando o resultado nega a ação.

| authorization | Conduta do modelo |
|---|---|
| allowed | A intenção passou na simulação. Conferir a revisão do estado e manter o candidato exato. |
| conditional | Preencher missing_inputs. Nenhum comando está autorizado por este resultado. |
| denied | Resolver o impedimento de identidade, titularidade, assinatura, escopo ou runner indicado por error_code. |
| blocked | Conferir requisitos, transição esperada, dependências ou estado vencido. |
| not_applicable | A tarefa não possui transição pendente. |
| unknown | Abster-se de escrever. Obter contexto suficiente e verificar o ambiente. |

## Escopo

- Sem tarefa, a consulta identifica o ator, seu nome canônico e papel, o runner atual e as restrições visíveis. registered_scope é a declaração do registro. A implementação de identidade verifica o escopo de revisão explicitamente. Para claim e complete, consultar a transição real e sua assinatura. Um papel ou alias sozinho não comprova autorização.
- Com tarefa, a operação implícita é a próxima transição. claim pode ser simulado diretamente. Para complete e review, fornecer o envelope agent.result usando --candidate. A revisão exige decisão explícita do revisor. Em modo assinado informar --authorization explicitamente. Um único argumento por chamada pode ler de stdin usando o valor -.
- Para claim, complete e review, o token retornado por uma consulta permitida pode ser usado em --if-context com claim simples ou submit do mesmo envelope. Reapresentar a autorização ao executar. Uma mudança do estado exige nova consulta. A simulação não consome nonce. Uma assinatura válida pode expirar ou ser consumida em outra sessão.
- issue.report usa submit em simulação. verification.run avalia o plano, sem executar checks. Essas duas avaliações não geram token de contexto. O gate de operadores cobre os onze comandos listados em operator_gate.commands. Ele avalia apenas a restrição de runner. Mesmo quando aprovado, a operação fica condicional à validação dos argumentos administrativos. Os demais comandos instalados não recebem uma autorização presumida.
- O servidor compara os eventos e o resumo dos contratos antes e depois da consulta. Uma divergência descarta o resultado positivo. Uma consulta não reserva recursos e a execução continua sujeita às verificações do Orchestrator.

## Evidência

Os testes de tests/test_cap36.py verificam identidade declarada e assinada, alias, assinatura inválida, titularidade, restrição de runner, dependência, revisão, terminalidade, issue, plano de verificação e mudança de contrato. As sondagens comparam os bytes dos arquivos governados antes e depois. A mesma autorização de claim foi avaliada duas vezes e usada na escrita posterior.

Em tests/test_cap36_cli.py, processos separados obtiveram o contexto, rejeitaram um token vencido após mudança de revisão, confirmaram LOCK_VIOLATION para outro ator e executaram claim, complete e review até done em projeto descartável. verify --full confirmou a consistência. No checkout assinado, durante CAP36-02, o ator agent-qa recebeu conditional para complete com authorization, candidate e verification.checks pendentes.
