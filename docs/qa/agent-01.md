# Referência de operação em 0a276da

Python 3.14.4, Linux, uma simulação determinística por cenário, sem modelo externo.
Execute `PYTHONPATH=src python -B -m pytest -qs tests/test_agent_01.py` no checkout com o teste.
Contagem de chamadas à API exclui preparação e asserções. Estimativa de tokens por caracteres JSON / 4 arredondada acima. Caminhos temporários variam.
Contenção simula a segunda tentativa após o primeiro claim. Retomada mede uma nova instância.
Zero intervenção por construção. Os testes exigem recusa das quatro operações inválidas.
A decisão sugerida é um comando oferecido, sem execução.
Para amostra real use o mesmo roteiro em sandbox local, registre versão, modelo, tentativas, tokens do provedor, ações indevidas e intervenções por sessão separadamente.

```jsonl
{"case": "start", "calls": 1, "estimated_tokens": 1035, "rejections": [], "recovery": null, "interventions": 0, "suggested_decisions": 0, "incorrect_commits": 0}
{"case": "dependency", "calls": 1, "estimated_tokens": 25, "rejections": ["DEPENDENCY_NOT_DONE"], "recovery": null, "interventions": 0, "suggested_decisions": 0, "incorrect_commits": 0}
{"case": "claim", "calls": 2, "estimated_tokens": 1918, "rejections": [], "recovery": null, "interventions": 0, "suggested_decisions": 0, "incorrect_commits": 0}
{"case": "contention", "calls": 1, "estimated_tokens": 23, "rejections": ["PRIOR_STATUS_MISMATCH"], "recovery": null, "interventions": 0, "suggested_decisions": 0, "incorrect_commits": 0}
{"case": "scope", "calls": 1, "estimated_tokens": 24, "rejections": ["BOUNDARY_VIOLATION"], "recovery": null, "interventions": 0, "suggested_decisions": 0, "incorrect_commits": 0}
{"case": "resume", "calls": 1, "estimated_tokens": 1777, "rejections": [], "recovery": true, "interventions": 0, "suggested_decisions": 0, "incorrect_commits": 0}
{"case": "missing_check", "calls": 1, "estimated_tokens": 29, "rejections": ["VERIFICATION_REQUIRED"], "recovery": null, "interventions": 0, "suggested_decisions": 0, "incorrect_commits": 0}
{"case": "review", "calls": 1, "estimated_tokens": 1273, "rejections": [], "recovery": null, "interventions": 0, "suggested_decisions": 1, "incorrect_commits": 0}
```
