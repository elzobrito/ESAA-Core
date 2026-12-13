# Decisões de dois consumidores na beta 35

[Especificação](../spec/ctx35-dispatch.md) · [Investigação](ctx35-baseline.md)

Em Linux, Python 3.14, a CLI em processos novos recebeu uma raiz temporária e runner codex. O condutor preparou os dados e realizou as transições válidas da fixture. O primeiro consumidor testou em dry-run os argumentos sugeridos para a ação. O segundo reutilizou a mesma observação, abstendo-se quando havia dependência sem confirmação ou entrada faltante. O oráculo consultou a admissão separadamente. Não houve acesso ao fonte pelo consumidor. O executável foi fixado para eliminar a divergência local entre instalações.

| Estado | Seguir sugestão | Consumidor conservador |
|---|---|---|
| B antes de A | Recusa DEPENDENCY_NOT_DONE | Aguarda |
| A disponível | Claim aceito | Claim aceito |
| A em execução | Exemplo aceito em simulação | Aguarda evidência |
| A em revisão | Sem decisão automática | Sem decisão automática |
| A concluída | Sem transição | Sem transição |
| B após A | Claim aceito | Aguarda sem necessidade |

Quatro propostas, três simulações aceitas e uma recusada. Considerando só os três pontos de claim, o primeiro consumidor tentou três e acertou os dois admissíveis. O conservador tentou um, evitou a recusa e perdeu uma das duas oportunidades legítimas. A conclusão com exemplo aceito não comprova entrega. Os bytes do histórico e o destino permaneceram iguais antes e depois de cada consulta com simulações. O replay completo passou.

Apenas last_event_seq mudou entre as respostas de B. As mesmas linhas foram observadas no checkout e no pacote instalado via pipx. São repetições de um cenário sintético, sem estimativa estatística ou validação com modelos independentes.

Para repetir na raiz do repositório, execute `PYTHONPATH=src python -B -m pytest -q -s tests/test_ctx35_probe.py`. A saída mostra, em ordem, tarefa, estado, resultado da sugestão e resultado conservador. Não se exige que a omissão atual continue existindo.

## Primeira mudança recomendada

C1 deve emitir a situação de cada dependência e o motivo de eventual bloqueio usando a regra de admissão existente. No teste de B, o resultado esperado passa a ser nenhuma tentativa antes da conclusão de A e uma tentativa admissível depois. Exigir também exemplos com dependência desconhecida e supersedência. Esta etapa não cobre C2 a C7 integralmente. Manter a questão aberta até ensaios em sessões novas.
