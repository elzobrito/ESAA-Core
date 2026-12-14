# ESAA — Event Sourcing for Autonomous Agents

<p align="center">
  <img src="docs/assets/esaa-logo.png" alt="ESAA state machine logo" width="960">
</p>

O ESAA governa o trabalho de agentes de código. Defina o que cada tarefa pode
alterar, revise a entrega e reconstrua o estado do projeto a partir do histórico.

[Experimentar](#experimente-um-hotfix) · [Documentação](#documentação-sob-demanda) · [Artigo](https://arxiv.org/abs/2602.23193) · [PyPI](https://pypi.org/project/esaa-core/)

## Instalação

O ESAA está em beta e requer Python 3.11 ou superior. Para usar a CLI em vários
projetos, instale a versão 0.5.0b39 com [pipx](https://pipx.pypa.io/).

```bash
pipx install esaa-core==0.5.0b39
esaa --version
```

Se preferir instalar com pip, crie um ambiente virtual. No Linux ou macOS, use
os comandos abaixo e mantenha o ambiente ativo durante os exemplos.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install esaa-core==0.5.0b39
esaa --version
```

## Experimente um hotfix

Crie uma pasta de demonstração. O `bootstrap` grava nela os contratos e guias
do perfil público. O cenário copia os contratos necessários para um workspace
temporário, onde registra uma issue, aplica a correção e passa pela revisão.

```bash
mkdir esaa-demo
cd esaa-demo
esaa bootstrap --profile public
esaa scenario hotfix
```

Trecho da saída:

```json
{
  "hotfix_task_id": "HF-ISS-HOTFIX-TRACE",
  "events_found": [
    "issue.report", "hotfix.create", "claim", "complete",
    "orchestrator.file.write", "review", "issue.resolve"
  ],
  "verify_status": "ok"
}
```

O Orchestrator aplica os efeitos aceitos e registra as transições. O histórico em
`.roadmap/activity.jsonl` permite reconstruir as projeções do projeto.

## Quickstart

Na pasta `esaa-demo` preparada acima, inicialize o histórico do projeto.
Para começar em outra pasta nova, execute primeiro `esaa bootstrap --profile public`
nela (sem o `bootstrap`, o `init` avisa e o uso posterior retorna `GOVERNANCE_FILES_MISSING` com recuperação `run_bootstrap`). Substitua `codex` pelo identificador do runner que executa o comando.

```bash
esaa --runner codex init
esaa verify
esaa eligible
esaa status
esaa task create --help
```

O projeto começa sem tarefas, pois o hotfix ocorreu no workspace temporário.
Por isso, `eligible_count` começa em zero. O comando `status` mostra um resumo
somente para leitura. O comando `verify` confere as projeções com o histórico.

| Código de saída | Significado |
| --- | --- |
| `0` | Comando concluído. Em consultas, confira também o estado retornado. |
| `1` | Erro de domínio, entrada, ambiente ou execução da CLI. |
| `2` | Argumentos inválidos, divergência ou corrupção detectada por `status` ou `verify`, verificação bloqueada em `verify`, cadeia bloqueada ou rompida (`verify --chain`) ou execução de `verification run` sem sucesso. |

## Operação por agentes

Antes do `claim`, consulte as [capacidades do agente](docs/qa/cap36.md),
o [diagnóstico preventivo](docs/qa/dg36.md) e a [autossuficiência da tarefa](docs/qa/ss36.md).
Na entrega, associe cada critério aos arquivos e verificações correspondentes.
Veja [revisão por evidências](docs/qa/ev36.md).

Desde a b38, o `complete` registra os hashes SHA-256 das saídas disponíveis e, quando
possível, o HEAD e a presença de alterações locais antes da aplicação dos arquivos.
Esse HEAD identifica a base observada. O commit que incorpora a entrega pode vir depois.

O `review-context` distingue o artefato registrado da cópia atual do arquivo.
Um hash coincidente confirma o conteúdo. Para confirmar a execução de um teste,
consulte a execução vinculada à entrega. Um relato em `--check` é uma declaração.

## Atualizar um projeto existente

Atualizar a CLI preserva os contratos ativos. Na raiz do projeto, simule a
migração antes de aplicar mudanças. Evite `bootstrap --force` para essa finalidade.

```bash
esaa contract migrate --dry-run
```

A simulação retorna `status=dry_run` e `applied=false`. Confira `files_planned` e
os campos ausentes, incompatíveis e personalizados em `fields`. Se
`migration_required=false`, os campos suportados já estão presentes.
Em caso de conflito, inspecione as diferenças com `esaa doctor` e resolva as
incompatibilidades antes de prosseguir.

Quando o plano estiver correto, um operador autorizado pode aplicar as adições
e conferir o histórico. Use o identificador real do operador.

```bash
esaa --runner human-terminal contract migrate
esaa verify --full
```

Guarde o caminho `backup_dir` devolvido pela migração. Para avaliar a reversão,
substitua `CAMINHO_DO_BACKUP` pelo valor recebido.

```bash
esaa --runner human-terminal contract revert --from CAMINHO_DO_BACKUP --dry-run
```

Após conferir o plano, retire `--dry-run` para restaurar e execute `esaa verify --full`.
Desde a b38, o comando recusa backups sem manifesto verificável e a reversão que invalidaria tarefas atuais.
Veja os [resultados da validação da b38](docs/qa/b38-results.md).

## Garantias por modo

O perfil público usa os padrões abaixo. A política fica em
`.roadmap/RUNTIME_POLICY.yaml`. Projetos existentes podem ter configurações diferentes.

| Aspecto | Perfil público | Controles opcionais |
| --- | --- | --- |
| Identidade | O agente declara `--actor` e `--runner`. | Após `actor bootstrap`, a identidade ativa exige autorização assinada com Ed25519 nas transições de tarefa. |
| Revisão | A política `qa_role` restringe a revisão por papel; novos workspaces (`bootstrap`) definem `qa_self_review: "forbid"` e registram `agent-qa-review` (workspaces existentes usam `warn` por padrão). | No modo `qa_role`, atores são autodeclarados: `qa_self_review` impede erro honesto, não evasão por troca de ator. Com identidade declarada e `qa_role`, `review_runner_separation: "enforce"` recusa o runner do `claim`/`complete`. |
| Escopo por tarefa | Novos workspaces (`bootstrap`) definem `task_write_scope: "enforce"`, rejeitando `file_updates` fora de `outputs.files ∪ targets` (`TASK_SCOPE_VIOLATION`). | Workspaces existentes mantêm `task_write_scope: "advisory"` por padrão, gravando `delivery.scope_warnings` no evento `complete` e expondo-os no `review-context`. |
| Comandos de operador | A validação de runner é permissiva. | Em `runner_validation: "strict"`, operações reservadas ao operador exigem runner registrado como `kind: human`. |
| Integridade | `verify` compara as projeções com o histórico. | `chain init` encadeia os eventos por hash. A identidade assinada usa uma referência de confiança externa ao workspace. |

Desde a b38, com identidade assinada, o revisor precisa ter um principal diferente
dos responsáveis pelo `claim` e pelo `complete`. O mesmo runner pode operar
principais distintos. A assinatura, por si só, não comprova revisão independente.
Consulte o [modelo de ameaças](docs/security/threat-model.md).

## Documentação sob demanda

| Necessidade | Referência |
| --- | --- |
| Começar e configurar o projeto | [Primeiros passos](docs/guides/esaa-getting-started.md) · [English](docs/guides/esaa-getting-started.en.md) |
| Entender o modelo e quando usar | [Por que ESAA](docs/guides/esaa-why.md) · [English](docs/guides/esaa-why.en.md) |
| Trabalhar com Codex ou Claude Code | [Runners](docs/guides/esaa-runners-codex-claude-code.md) · [English](docs/guides/esaa-runners-codex-claude-code.en.md) |
| Operações, arquitetura e recuperação | [Referência CLI](docs/guides/esaa-cli-reference.md) · [English](docs/guides/esaa-cli-reference.en.md) |
| Exemplos de uso | [Cenários](docs/guides/esaa-cenarios.md) · [English](docs/guides/esaa-cenarios.en.md) |
| Plugins | [Autoria](docs/plugins/authoring.md) · [Instalação](docs/plugins/installing.md) · [Ciclo](docs/plugins/lifecycle.md) · [Segurança](docs/plugins/security.md) |
| Modelo de ameaças | [Português](docs/security/threat-model.md) · [English](docs/security/threat-model.en.md) |
| Contribuir com o Core | [AGENTS.md](AGENTS.md) · [CONTRIBUTING.md](CONTRIBUTING.md) |

Os guias do repositório explicam o Core; os guias empacotados atendem projetos
consumidores e não precisam ser cópias deste README. Os perfis PARCER são
referências por papel, sem leitura obrigatória de todos os perfis.

## Desenvolvimento

No checkout, use a fonte local para evitar importar uma instalação antiga. Em
workspaces com identidade assinada, a verificação exige a referência de confiança
externa do projeto configurada em `ESAA_TRUST_ROOT`.

```bash
PYTHONPATH=src python -B -m esaa --help
PYTHONPATH=src python -B -m pytest -q
PYTHONPATH=src python -B -m esaa --root . verify
```

Mudanças de comportamento exigem evidência proporcional; veja CONTRIBUTING.
Não há aprovação de release implícita no sucesso dos testes locais.

## Referência acadêmica e licença

[Artigo ESAA](https://arxiv.org/pdf/2602.23193).

```bibtex
@article{santos2026esaa,
  title={ESAA: Event Sourcing for Autonomous Agents in LLM-Based Software Engineering},
  author={Santos Filho, Elzo Brito dos},
  year={2026},
  note={Preprint}
}
```

MIT. Autor: Elzo Brito dos Santos Filho.
