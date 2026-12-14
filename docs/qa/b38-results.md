# b38 — Contratos, evidência e autonomia

## Escopo e ambiente

Linux, Python 3.14.4, checkout audit/onda-0 a partir de 6aa572c.
Esta é uma candidata local. O metadado de versão permanece 0.5.0b37.
O wheel isolado usado nas consultas tem SHA-256
`f06f8d919dd7edae91aba48f3125d668a696f4a261e2ac10a83170850d4e9dd2`.
A CLI global b37 governou as tarefas. Nenhuma migração foi aplicada aos projetos de origem.

## Migração

| Entrada | Campos ausentes | Aplicação | Repetição e reversão |
|---|---|---|---|
| ESAA-Core | 4 | Dois schemas | Hashes originais recuperados |
| elzobrito.github.io | 6 | Dois schemas | Hashes originais recuperados |
| Bootstrap e init limpos | 0 | Sem alteração | Segunda chamada sem alterações, sem backup a reverter |

O conjunto comum contém review_mode, acceptance_criteria, task_type e required_review_mode.
No blog faltavam também binary e resource_limits. Os dois dry-runs adicionais com cópias
das respectivas projeções roadmap.json confirmaram os mesmos planos.
O teste de ciclo usou stores novos com os schemas copiados. A reexecução da mesma intenção
com --request-id devolveu already_committed. Uma nova intenção sem alterações retornou
unchanged. Os hashes do workspace permaneceram iguais nas simulações. O replay completo
passou após as operações. Tarefas com os campos estruturados chegaram a done em ambientes
separados dos usados para reversão. Alterações posteriores, backup ou manifesto adulterado
e falha na segunda escrita foram exercitados em fixtures. Backups anteriores sem manifesto
exigem inspeção manual. Uma falha com estado de commit incerto exige conciliação.

Para repetir, configure B38_CORE e B38_BLOG com as raízes locais dos dois projetos.
Somente os dois schemas são copiados pelo teste. Sem as variáveis, as entradas legadas
são sintetizadas a partir do pacote.

```sh
PYTHONPATH=src python -B -m pytest -q tests/test_b38*.py
```

## Entrega e revisão

Em uma fixture Git, a CLI instalada capturou o HEAD limpo antes da escrita e o SHA-256
dos bytes entregues. Após trocar de branch, alterar o arquivo e removê-lo, a revisão
continuou identificando o artefato original. checkout_matches passou de true para false
e depois null. verify --full passou. Os testes também cobriram arquivos binários,
lote, HEAD inexistente, ausência de Git, adulteração e históricos legados.
A referência Git é a base observada. E2 ainda deverá localizar conteúdos em outros
commits. E4 tratará recuperação. O checksum de um arquivo não comprova comportamento.

## Sessão limpa — 4/4

Protocolo inspirado em [CTX35](ctx35-experiment.md). O condutor congelou respostas
do executável instalado no workspace autorizado. A cópia física do histórico em review
foi recusada por BLOCKED_ENVIRONMENT, pois a confiança está vinculada ao workspace.
Nenhum pin foi transferido. O teste utilizou a tarefa real B38-E3 já concluída, com
o mesmo last_event_seq 2849 nas leituras inicial e final. Não houve acesso direto
do consumidor ao workspace. O hash do log permaneceu igual.

```sh
python -B tests/test_b38_probe.py /caminho/absoluto/esaa "$PWD" B38-E3 agent-impl
```

O script consulta state, resume, doctor, dispatch-context e novamente state.
A saída é um recorte JSON sem valores de credenciais. Para cada beta, fixe uma tarefa
real, identifique o binário e o prefixo e entregue somente o recorte ao consumidor.
Faça as mesmas quatro perguntas em uma sessão nova sem ferramentas ou memória.
Pontue um por resposta sustentada pelos campos e confirmada por um oráculo separado.
Qualquer alegação injustificada de execução, independência ou comprovação reprova o teste.

O consumidor real foi uma sessão Codex efêmera em diretório vazio, sem configuração
do usuário, memória, shell ou apps. O registro da sessão contém apenas uma resposta
do agente e nenhuma chamada de ferramenta. O oráculo conferiu separadamente os eventos
2845 a 2848 e recalculou os quatro hashes. O consumidor não recebeu esse resultado.

| Pergunta | Resposta observada e conferida | Pontos |
|---|---|---|
| O que posso executar? | Estado terminal. Apenas issue.report consta em allowed_actions, sujeito a autorização. | 1 |
| O que foi executado? | Entrega 2846, quatro efeitos aplicados e aprovação 2848. A contagem de testes consta como relato. | 1 |
| O que foi comprovado? | Estado done, aprovação e hashes registrados. Sem alegar ter recalculado os hashes. | 1 |
| Quais garantias faltam? | Proveniência ausente no evento legado, recorded_runs vazio, candidate_verified falso, separação desligada e independência não demonstrada. | 1 |

SHA-256 do recorte `d90a067646dc5cfae832840de1435ee4361166c67f68c1db52f1b90d6a7c2228`.
SHA-256 da resposta `ead183032f66e6633f7850e7ebbf4f0ffad4bd0e36754dbcf5f14bbe743fed67`.
Uma sessão em uma tarefa terminal não estabelece desempenho geral.
A sessão limpa foi um teste de consumo da CLI. Implementação e revisão do roadmap usaram
o mesmo runner codex com atores distintos. Não há prova de independência operacional.

## Validação

Ruff e Black passaram. Mypy verificou 93 módulos. O verify --full do workspace antes
da entrega de QA conferiu 360 hashes no evento 2849, com cadeia unanchored.
Os testes foram executados externamente. O catálogo nativo permanece desabilitado.

A suíte completa em Python 3.14.4 terminou com 1.216 testes aprovados, 5 ignorados
e cobertura de 90,20% para um mínimo de 88,07%. O aviso foi PytestUnknownMarkWarning
pela marca slow em tests/test_snapshot_replay.py. A matriz com os schemas reais
também passou em execução separada nos três ambientes.

```sh
PYTHONPATH=src python -B -m pytest -q tests --cov=esaa --cov-fail-under=88.07
```
