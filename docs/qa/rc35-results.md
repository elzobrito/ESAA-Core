# RC35 — Recuperação por código para agentes

A cobertura do catálogo passou de 7/125 para 125/125 códigos de rejeição. Outras 22 regras cobrem diagnósticos, telemetria e falhas de execução fora de ALL_CODES. O inventário testa a presença de uma etapa distinta por código. Os cenários abaixo exercitam um subconjunto dessas falhas no runtime.

## Consumo

Na raiz do checkout, usar o código local até instalar uma versão que inclua a mudança.

```sh
PYTHONPATH=src python -m esaa recovery
PYTHONPATH=src python -m esaa recovery STALE_STATE_HASH
PYTHONPATH=src python -m esaa --root "$PROJETO" --runner codex --recovery dispatch-context "$TAREFA"
```

O primeiro comando fornece canonical, supplemental e rules. A consulta individual funciona sem projeto inicializado. Um código externo recebe known=false, strategy=halt e requires_human=true. O agente deve tratar uma versão desconhecida do protocolo da mesma forma.

Com --recovery antes do comando, consumir JSON e respeitar o canal de cada resultado. Desabilitar ESAA_DEBUG para leitura automática. Tabelas e JSONL não transportam os metadados adicionais de um objeto JSON.

| Situação | Onde ler |
|---|---|
| Erro de domínio ou uso | stderr com error_code e recovery, saída 1 ou 2 respectivamente |
| verify, chain verify ou status em JSON | stdout com recovery quando a verificação sinaliza erro. Ver também warnings em verify |
| dispatch-context e next_context | admission.requirements com code e recovery por pendência. O campo next_operation continua governando a admissão |
| Escrita aceita com --include-context e falha ao ler | stdout com committed=true, context_error e context_recovery. Reconsultar apenas o contexto |
| verification run e verification result com evidência negativa | stderr com error_code e recovery. stdout contém a evidência íntegra. Saída 2 para execução malsucedida, 0 para consulta bem-sucedida da evidência |
| process, doctor e task lint | Linhas de results, operations ou findings com a orientação local |
| activity list em JSON | recovery_by_event_seq usa o número do evento output.rejected como chave textual. Os eventos continuam íntegros |

O agente deve usar version=1, strategy, step e operation sem interpretar error_message. Os identificadores são simbólicos. Nunca repassar strings do catálogo ao shell. Ao renovar contexto, validar a tarefa, ator, runner, escopo e pré-requisitos antes de usar o novo next_command_argv. Descartar o token obsoleto. Se a dependência continua pendente, consultar eligible e aguardar sua conclusão.

Na consulta sem contexto, 40 códigos canônicos orientam corrigir a intenção, 32 escalar, 20 parar, 18 renovar contexto, 12 reconciliar e 3 diagnosticar. requires_human é verdadeiro em 53 casos, incluindo APPEND_VERIFY_FAILED. Uma orientação não concede permissão para executar a operação.

1. Para committed, preservar a gravação confirmada. Para unknown, verificar o estado, o histórico e os efeitos antes de qualquer reenvio. reconcile_before_resubmit exige essa conferência. A falha pode ter ocorrido depois de uma gravação.
2. Com requires_human, encaminhar ao operador autorizado. Em falha de integridade, preservar as evidências. Nunca alterar diretamente o histórico, as projeções ou as credenciais.
3. Só repetir uma leitura se retryable=true. STORE_LOCK_TIMEOUT em leitura reconhecida admite uma tentativa adicional após 1000 ms. Controlar o orçamento por intenção original, sem renová-lo ao receber outro erro. A CLI não executa a repetição. Mesmo um dry-run não habilita repetição genérica.
4. Com retryable=false, proibir a repetição do mesmo pedido. Uma intenção corrigida depende de nova avaliação. Consultar o catálogo para códigos registrados apenas em eventos ou telemetria. Um defeito interno inesperado continua propagando a exceção.

## Evidências locais

Reprodução em fixtures descartáveis, com ESAA_TRUST_ROOT ausente e PYTHONPATH=src.

```sh
python -B -m pytest -q tests/test_rc35_recovery.py tests/test_rc35_cli.py
```

- 12 testes passaram. A comparação do inventário também verifica orçamento, fallback e exclusividade das etapas. As duas sondagens da linha de base preservaram o SHA-256 do log e agora indicam etapas diferentes.
- Processos separados descartaram uma intenção vencida e confirmaram um único claim após novo dispatch. A tarefa dependente ficou sem comando executável até satisfazer o requisito.
- Uma falha injetada na leitura após claim deixou um evento confirmado. A nova consulta indicou complete sem modificar o log.
- Divergência de projeção e JSONL inválido produziram diagnóstico e parada, respectivamente. Nenhum reparo foi executado.
- Com executor de verificação simulado, o resultado negativo persistiu com digest válido e foi relido sem nova execução. Este teste não certifica a infraestrutura Docker.
- Ruff, Black e mypy passaram. A validação não inclui instalação global ou publicação.

A suíte geral coletada durante a implementação passou com 1.121 testes, 5 pulados, 88,64% de cobertura e um aviso sobre pytest.mark.slow em test_snapshot_replay.py. A coleta precedeu os últimos testes de QA e a indexação em activity list. A rodada focada posterior com os dois módulos RC35 e test_agent_04 passou com 13 testes e 96,55% de cobertura de linhas de recovery.py. As contagens se sobrepõem.
