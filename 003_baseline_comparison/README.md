# 003. GPU 서빙 정책 비교

LRU·LFU·FIFO·UniCache를 QuotaServe와 비교한다. 이 평가의 전체·앱별 결과는 [KSC 최종 제출본 표 1](../docs/01_ksc/paper/KSC2026_246_장영욱_정유진_출판용.md#42-결과)에 실렸다. 구성 요소를 제거한 실험은 [004 Ablation Study](../004_ablation_study/README.md)에 정리한다.

## 측정 조건과 비교군

- 개인 AWS 계정의 서울 `ap-northeast-2a`, **온디맨드 g5.xlarge** 1대, A10G 24 GB, driver 595.91.07.
- Llama-3.2-3B-Instruct BF16, 모델 revision `0cb88a4f764b7a12671c53f0838cd831a0843b95`. 모델 파일 해시는 기존 측정과 모두 일치한다.
- 기존 180세션·1,800요청을 그대로 재생한다. Chat 60세션·600요청, Agent 120세션·1,200요청, 세션당 10턴. 세션 시작 일정은 고정하며 다음 턴은 응답 완료 후 Chat 20초·Agent 1초 뒤 전송한다.
- KV 13,713,014,784 bytes, 사용 가능 7,472블록 × 16토큰, 동시 실행 64개, 문맥 16,384토큰. 앱 간 캐시는 분리하고 동일 앱의 세션 간 공유는 허용한다.
- UniCache와 KSC 제출 구성은 2026-10-25에 같은 인스턴스에서 각 1회 측정했다. 매번 서버를 새로 시작하고 예열 후 캐시와 정책 상태를 초기화했다. LRU·LFU·FIFO는 보존된 기존 측정 1회씩을 사용했다.
- UniCache는 [공식 SimpleHYBRID revision bc51340](https://github.com/xsyslab/UniCache/tree/bc51340e3d8a623ecdfc6372ed8b64ec978f1b15)의 Chat·Agent 경로를 V1에 이식했다. 공식 기본 로그정규 CDF(Chat μ=4.77, σ=1.279; Agent μ=1.81, σ=1.092), 최근 500개 적중 관측, 큐 간 감쇠 0.95와 온라인 가중치 규칙을 유지했다. 평가의 고정 요청 간격이나 미래 턴 정보는 정책에 전달하지 않는다. 단일 턴·OPT는 평가 범위에 포함하지 않는다.
- 최종 엔진 commit: `1fc61b39a8f589b107a40d58f52f802c6c00af1e`; 실행 하네스 commit: `737bb995867f77b9ead48c1ab43820949db9f617`. editable 설치의 패키지 버전 문자열은 설치 당시 commit을 나타내므로, 실행 소스는 manifest의 파일 해시와 runtime의 Git revision으로 식별한다.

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
| Chat | UniCache | 628.77 | 2,604.00 | 5.252 |
| Chat | QuotaServe | 533.47 | 2,143.84 | 26.539 |
| Agent | LRU | 358.12 | 1,099.49 | 74.987 |
| Agent | UniCache | 376.91 | 992.93 | 75.622 |
| Agent | QuotaServe | 336.79 | 953.91 | 75.166 |

## 재집계

저장소 루트에서 실행한다. `gpu_baselines`에는 LRU·LFU·FIFO, `gpu_extensions`에는 UniCache와 QuotaServe 원자료가 있다. 보존 기록의 QuotaServe 정책 ID는 `quotaserve_no_retired`다.

```sh
python3 002_serving_experiments/runner.py analyze \
  --output 003_baseline_comparison/gpu_ksc_comparison.json
```

Matplotlib을 설치한 환경에서 비교 그림(PNG·SVG)을 생성한다.

```sh
.venv/bin/python 002_serving_experiments/runner.py plot \
  --output-dir 003_baseline_comparison/figures
```

## 검증과 해석의 한계

- 정책별 1회 측정이며 재집계는 총 9,000요청에서 입력·출력 길이와 저장된 요약 지표를 검증한다.
- 최종 UniCache는 실제 scheduler admission 이후에 통계를 갱신한다. 조회 단계에서 통계를 갱신하던 예비 실행은 최종 비교에서 제외했다.
- GPU 서버에서 정책·UniCache 원본 대조·scheduler admission 회귀 테스트 62개와 하네스 테스트 10개가 통과했다.
- 생성한 토큰 ID에는 정책 간 차이가 있다. 다음 턴은 원본 입력을 사용하고 출력 토큰 수는 원본 응답 길이로 고정한다.

## 자료

- [LRU·LFU·FIFO 실행 명세](../002_serving_experiments/results/gpu_baselines/manifest.json)
- [UniCache·QuotaServe 실행 명세](../002_serving_experiments/results/gpu_extensions/manifest.json)
- [GPU·모델·패키지·소스 환경](../002_serving_experiments/results/gpu_extensions_setup/runtime.json)
- [배포 명세](../002_serving_experiments/results/gpu_extensions_setup/deployment.json)
- [테스트 로그](../002_serving_experiments/results/gpu_extensions_setup/policy-tests.log)
- [보존 데이터 정리 이력](../002_serving_experiments/results/METADATA_PROVENANCE.md)
