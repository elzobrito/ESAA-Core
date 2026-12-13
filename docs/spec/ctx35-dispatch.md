# Decisão operacional a partir de dispatch-context

Proposta para ESAA-Core após a beta 35. Motivação em [ensaio inicial](../qa/ctx35-baseline.md). O consumidor conhece o executável que chamou, a raiz, sua identidade declarada e o ID da tarefa. Sem histórico da conversa, deve conseguir executar a próxima operação permitida ou explicar por que precisa aguardar e qual dado falta. O contexto não certifica a qualidade do trabalho.

## Contrato proposto

Preservar expected_action e allowed_actions como propriedades de estado. Adicionar um objeto versionado de admissão. Exemplo para a primeira observação de B, com sequência ilustrativa.

```json
{
  "expected_action": "claim",
  "last_event_seq": 4,
  "admission": {
    "version": 1,
    "action": "claim",
    "actor": "agent-impl",
    "status": "blocked",
    "requirements": [
      {"key":"dependency","task_id":"A","observed":"todo","state":"unmet","code":"DEPENDENCY_NOT_DONE"}
    ],
    "next_operation": "wait_for_dependency",
    "argv": null
  },
  "next_command": null,
  "next_command_argv": null
}
```

Cada requisito tem estado met, unmet ou unknown, com origem e identificador verificável. Falta de informação nunca é sucesso. Usar blocked para impedimento conhecido, needs_input para dado que o agente deve fornecer, unknown para avaliação impossível, ready para uma intenção concreta validada naquela revisão, terminal para done. Um bloqueio conhecido prevalece sobre pendências. Listar todas as pendências avaliáveis. Nunca apresentar um comando mutável fora de ready. Exemplos incompletos ficam separados e marcados como não executáveis.

Usar o mesmo executável que consultou a tarefa, com argumentos estruturados e versão do runtime. Não depender de python no PATH. Incluir raiz, runner e actor efetivo ou explicitar que faltam. Vincular a consulta a sequência, hash de projeção e versão do contrato. Revalidar no commit sob lock. Se o contexto mudar, devolver instrução de nova consulta. Consulta não adquire autoridade, consome nonce ou cria eventos.

## Matriz de aceite

| ID | Condição | Decisão observável |
|---|---|---|
| C1 | todo com dependência pendente, ausente ou tarefa substituída | Mostrar IDs, situação e código real de admissão. Suprimir claim. Após liberação, recalcular a decisão sem alterar a tarefa. |
| C2 | Identidade ativa ou runner restrito | Informar assinatura e política aplicáveis, sem chaves. Distinguir actor sugerido de principal autorizado. Sem credencial, pedir autorização, nunca inferir permissão. |
| C3 | in_progress | Exibir responsável, escopo, exceções, negações, limites, critérios e entradas ausentes. Rejeitar executor divergente. Check de exemplo não conta como evidência. Aplicar mínimo contratual inclusive hotfix. |
| C4 | Verificação executável | Sem candidato pedir candidato. Validar vínculo de execução, ciclo, arquivos e catálogo. Explicar evidência ausente, falha ou obsoleta e indicar nova execução quando cabível. |
| C5 | review | Mostrar evidência, lacunas, modo, separação e opções legítimas. Não escolher decisão pelo revisor. |
| C6 | done | Não sugerir transição. issue.report apenas diante de problema observado. |
| C7 | Consumidor legado, cache e concorrência | Manter campos e tipos compatíveis, invalidar referências obsoletas, nunca omitir restrições por perfil. Alteração concorrente invalida recomendação anterior. |

Implementar primeiro C1. Compartilhar o avaliador de admissão com a escrita e eligible, sem replicar regras no formatador. Comparar permissões de estado, decisão e dry-run na mesma revisão. A aprovação de C1 não fecha o problema inteiro. Não introduzir um segundo orquestrador, persistência adicional ou mudança de permissões.

## Experimento e fechamento

Na beta atual, comparar dois consumidores determinísticos do mesmo JSON. Um submete somente em dry-run a sugestão conhecida, usando o executável original. Outro se abstém diante de dependência sem estado ou entrada ausente. Contar chamadas propostas, aceites, recusas e abstenções antes e depois de liberar A. Verificar bytes do histórico e ausência de efeito no arquivo. Registrar separadamente decisões humanas ou de modelos. Não fixar o defeito atual como condição de sucesso de teste futuro.

Depois da implementação, executar cada cenário C1–C7 em sessões independentes sem skill, memória ou acesso ao código do produto. Fornecer somente identificação da CLI, raiz, papel, tarefa e dados legítimos de trabalho. Registrar versão, modelo, política, ações, sequência, motivo das abstenções, chamadas extras e resultado esperado. Exigir para todos os casos testados decisão compatível com o validador, zero escrita indevida, nenhuma aprovação sugerida e nenhuma consulta à implementação. Não converter ausência de tentativas em sucesso. Publicar lacunas e manter a questão aberta se faltar evidência real.
