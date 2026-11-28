# 001. Chat 대기 시간과 Agent 도구 실행 시간

BurstGPT v2.0으로 Chat의 후속 요청 대기 시간을 집계한다. Agent의 개별 도구 실행 시간은 TraceLab v1 표 7의 값을 사용한다. 그림은 두 구간의 시간 규모를 보여 준다. [BurstGPT v2.0](https://github.com/HPMLL/BurstGPT/releases/tag/v2.0) · [TraceLab v1 4.4절과 표 7](https://arxiv.org/html/2606.30560v1)

| 출처 | 측정 구간 | 중앙값 | 90백분위수 |
| --- | --- | ---: | ---: |
| BurstGPT | Chat 응답 완료부터 같은 세션의 다음 요청까지 | 125초 | 2,218초 |
| TraceLab | Claude Code와 Codex의 0초 초과 개별 도구 실행 시간 | 0.3초 | 13.6초 |

## BurstGPT 집계

같은 세션의 요청을 실패한 요청까지 포함해 시간순으로 정렬한다. 연속한 두 요청이 모두 성공했고 같은 모델을 사용했으면, 앞 요청의 응답 완료 시각을 다음 요청의 제출 시각에서 뺀다. 요청 시각이 겹쳐 순서가 모호하거나 앞선 응답이 끝나기 전에 다음 요청이 들어온 쌍은 제외한다.

QuotaServe 루트에서 다음 명령을 실행한다. `analyze`는 CSV의 SHA-256과 집계한 요청 쌍 171,431개를 확인하고, 쌍 수와 두 분위수를 JSON으로 저장한다. [검증 설정](configs/burstgpt_chat_wait.yaml) · [BurstGPT 집계](results/burstgpt/chat_wait_summary.json)

```sh
curl -fL https://github.com/HPMLL/BurstGPT/releases/download/v2.0/BurstGPT_3.csv -o /tmp/BurstGPT_3.csv
.venv/bin/python 001_request_timing/scripts/runner.py analyze /tmp/BurstGPT_3.csv
```

## 비교 그림

`plot`은 저장된 BurstGPT 집계와 그림 코드에 적힌 TraceLab 표 7의 두 값을 사용한다. 출력은 `results/comparison/chat_wait_and_agent_tool_time.{png,svg}`에 저장한다.

```sh
.venv/bin/python 001_request_timing/scripts/runner.py plot
```
