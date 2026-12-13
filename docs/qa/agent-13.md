# Operação por agentes após ESAA-AGENT-01 a 12

Linux, Python 3.14.4, checkout 0.5.0b34 com alterações locais sobre 0a276da. Referência em [agent-01.md](agent-01.md). Execução determinística local, uma repetição por cenário. Sem amostra controlada de sessões de modelos reais. Estimativa de tokens por caracteres de JSON divididos por quatro, arredondada acima. O comprimento do caminho temporário pode variar.

## Comparação com os mesmos argumentos

| Cenário | Chamadas em cada versão | Tokens antes | Tokens depois | Resultado |
|---|---:|---:|---:|---|
| Início | 1 | 1035 | 1036 | Contexto entregue |
| Dependência | 1 | 25 | 25 | DEPENDENCY_NOT_DONE |
| Claim e contexto | 2 | 1918 | 1949 | Inclui pré-requisitos |
| Segunda tentativa | 1 | 23 | 23 | PRIOR_STATUS_MISMATCH |
| Limite de escrita | 1 | 24 | 24 | BOUNDARY_VIOLATION |
| Retomada | 1 | 1777 | 1807 | 1 de 1 em nova instância |
| Verificação ausente | 1 | 29 | 29 | VERIFICATION_REQUIRED |
| Revisão | 1 | 1273 | 1201 | Sugestões de decisão passaram de uma para zero |
| Total | 9 | 6104 | 6094 | Quatro recusas esperadas em cada versão |

## Opções novas

- Com o mesmo estado de tarefa, o JSON completo mediu 7245 caracteres e o mínimo com cache confirmado, 1604. Economia de 77,9% nesse caso. A meta de 40% não foi atingida no roteiro padrão. O cliente precisa reter o schema e informar o hash correto para omiti-lo.
- Para claim, complete e review explícito seguidos de consulta, a opção --include-context reduziu seis chamadas a três (50%, meta experimental de 30%). As respostas passaram de 4500 para 4526 tokens estimados. A opção economiza viagens à CLI, sem garantir redução de tokens.
- Retomar uma instância funcionou em uma tentativa. A meta de 95% de recuperação autônoma por modelos permanece sem amostra representativa.
- O teste com dois envios concorrentes aceitou uma intenção e retornou o recibo da outra. Nenhum segundo efeito foi aplicado após a interrupção simulada. Recibo de evento não garante aplicação de arquivo. Conferir effects recover --dry-run antes de reparar. Em identidade ativa, reenvios exigem autorização válida com novo nonce.
- No perfil assinado, o papel de implementação não obteve o contexto reservado a QA. A revisão assinada de fixture passou no replay completo. Não há prova de independência entre modelos. Verificações executáveis simulam o executor em fixture, sem atestar Docker real.
- A regressão ampliada de CLI, dispatch, replay, projeções e verificação passou em 167 casos antes do fechamento da revisão contextual. A checagem de estilo encontrou 31 ocorrências, resolvidas no HF-ISS-AGENT-LINT. Não houve publicação, alteração do pacote instalado ou migração de contratos ativos.

## Reprodução local

```bash
PYTHONPATH=src python -B -m pytest -p no:cacheprovider -qs tests/test_agent_[0-9][0-9].py
ruff check src tests
mypy src/esaa --no-incremental
```

Para medir agentes reais, repetir o roteiro em sandboxes isoladas por modelo e versão, contabilizando chamadas, tokens efetivos, decisões indevidas, recuperações e intervenções. Manter séries distintas por perfil de identidade e estado do cache.
