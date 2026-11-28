# 003. A10G 캐시 정책 비교

LRU, LFU, FIFO, UniCache, QuotaServe에 공용 요청 1,800개를 한 번씩 재생했다. 모든 정책에 같은 GPU 사양, 모델, KV 캐시 용량을 적용했다. 캐시는 같은 앱에 속한 세션 사이에서 공유한다. 기준 정책은 LRU다. [KSC 논문 4.2절](../docs/01_ksc/paper/KSC2026_246_장영욱_정유진_출판용.md#42-결과)

TTFT는 요청을 보낸 시점부터 첫 토큰을 받기까지 걸린 시간이다. p95는 요청별 TTFT의 95백분위수다. 캐시 적중률은 전체 입력 토큰 중 접두 캐시에 적중한 토큰의 비율이다.

## 전체 결과

| 정책 | 평균 TTFT (ms) | p95 TTFT (ms) | 적중률 (%) |
| --- | ---: | ---: | ---: |
| LRU | 424.64 | 1,632.36 | 64.638 |
| LFU | 1,763.01 | 6,526.52 | 34.205 |
| FIFO | 1,189.33 | 4,749.14 | 41.553 |
| UniCache | 460.86 | 1,739.69 | 63.108 |
| QuotaServe | 402.35 | 1,772.83 | 66.519 |

## 앱별 결과

| 앱 | 정책 | 평균 TTFT (ms) | p95 TTFT (ms) | 적중률 (%) |
| --- | --- | ---: | ---: | ---: |
| Chat | LRU | 557.68 | 2,118.73 | 16.793 |
| Chat | LFU | 2,133.85 | 6,498.41 | 5.703 |
| Chat | FIFO | 1,422.83 | 4,976.89 | 14.482 |
| Chat | UniCache | 628.77 | 2,604.00 | 5.252 |
| Chat | QuotaServe | 533.47 | 2,143.84 | 26.539 |
| Agent | LRU | 358.12 | 1,099.49 | 74.987 |
| Agent | LFU | 1,577.59 | 6,526.52 | 40.370 |
| Agent | FIFO | 1,072.59 | 4,668.75 | 47.408 |
| Agent | UniCache | 376.91 | 992.93 | 75.622 |
| Agent | QuotaServe | 336.79 | 953.91 | 75.166 |

## 저장된 측정과 재집계

`results/a10g_policy_measurements/`에는 정책별 요청 기록과 서버 지표가 있다. `run_metrics.jsonl`은 정책별 실행 경과 시간, 블록 회수량, 블록 크기, vLLM 커밋을 담는다.

QuotaServe 루트에서 다음 명령을 실행한다. `analyze`는 측정 기록을 공용 입력과 대조한 뒤 전체·앱별 지표를 계산한다. `plot`은 TTFT, 캐시 적중률, 블록 회수량을 그림으로 만든다.

```sh
.venv/bin/python 003_baseline_comparison/scripts/runner.py analyze
.venv/bin/python 003_baseline_comparison/scripts/runner.py plot
```

`results/policy_comparison_report/`에 집계 `policy_comparison.json`과 그림 `a10g_cache_policy_comparison.{png,svg}`를 저장한다.

## GPU 측정

A10G와 모델을 준비한 뒤 다음 명령을 실행한다. `replay_policies.yaml`에서 정책 목록과 반복 횟수를 지정한다. `--output`에는 새 디렉토리 경로를 지정한다. [GPU 실험 준비](../002_serving_experiments/README.md#gpu-환경-준비) · [replay_policies.yaml](configs/replay_policies.yaml)

```sh
../vllm/.venv/bin/python 003_baseline_comparison/scripts/runner.py run \
  --output 003_baseline_comparison/results/a10g_policy_measurements_new
```
