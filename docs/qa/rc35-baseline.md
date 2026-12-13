# RC35 — Diagnóstico antes da mudança

Em 0.5.0b35 com C1–C7, executar na raiz com PYTHONPATH=src e sem ESAA_TRUST_ROOT em fixtures públicas descartáveis.

```sh
python -c 'from esaa.reject_codes import ALL_CODES; from esaa.errors import recovery_hint; print(len(ALL_CODES),sum(recovery_hint(c)["category"] != "unknown" for c in ALL_CODES))'
root=$(mktemp -d);
ee(){ python -B -m esaa --root "$root" --runner codex --recovery "$@";
};
ee bootstrap --profile public >/dev/null;
ee init >/dev/null;
ee task create A --kind impl --title A >/dev/null;
ee task create B --kind impl --title B --depends-on A >/dev/null;
sha256sum "$root/.roadmap/activity.jsonl";
ee claim B --actor agent-impl --dry-run || :;
ee --if-context stale claim A --actor agent-impl --dry-run || :;
sha256sum "$root/.roadmap/activity.jsonl"
```

Resultado inicial de 7/125 específicos e 118 desconhecidos. DEPENDENCY_NOT_DONE e STALE_STATE_HASH produzem inspect_state, exigindo humano até para renovar contexto. O SHA-256 do log permaneceu igual nos dois dry-runs. execution.py também registra ATTEMPT_TIMEOUT e LLM_PARSE_FAILED. A CLI usa VERIFY_FAILED e INTERNAL_ERROR na telemetria. Exceções, retornos de verify/verification run, parsing e requisitos do dispatch seguem caminhos distintos.

| Situação | Conduta esperada |
|---|---|
| Contexto ou dependência | Atualizar a leitura e recalcular a intenção após satisfazer o requisito |
| Entrada inválida | Corrigir a entrada indicada e validar novamente |
| Bloqueio transitório | Limitar repetição a uma leitura comprovada, com espera e orçamento explícitos |
| Escrita incerta | Reconciliar o estado persistido antes de decidir sobre nova intenção |
| Integridade, autoridade ou código externo desconhecido | Parar e encaminhar à autoridade adequada, sem alterações automáticas |

Aceite exige igualdade entre catálogo canônico e regras específicas, cobertura dos códigos adicionais, preservação dos canais e códigos de saída e ausência de mutações causadas por sugestões. Testar o consumo por JSON sem depender da mensagem textual.
