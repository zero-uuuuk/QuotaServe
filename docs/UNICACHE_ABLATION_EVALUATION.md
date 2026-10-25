# UniCache 및 QuotaServe ablation GPU 평가

측정일: 2026-10-25. 새 네 정책의 최종 측정 7,200개 요청과 기존 기준 기록 7,200개 요청을 검증해 집계하였다.

이 문서의 ‘QuotaServe (전체)’는 우선 회수를 포함한 과거 구성이다. 제출 원고는
‘연결 제거 블록 우선 회수 제외’를 기준으로 사용하며, 이 기준에서 한 요소씩
제거한 새 측정은 [두 ablation 평가](NO_RETIRED_ABLATION_EVALUATION.md)에 정리한다.

## 조건과 비교 범위

- 개인 AWS 계정의 서울 `ap-northeast-2a`, **온디맨드 g5.xlarge** 1대, A10G 24 GB, driver 595.91.07.
- Llama-3.2-3B-Instruct BF16, 모델 revision `0cb88a4f764b7a12671c53f0838cd831a0843b95`. 모델 파일 해시는 기존 측정과 모두 일치한다.
- 기존 180세션·1,800요청을 그대로 재생한다. Chat 60세션·600요청, Agent 120세션·1,200요청, 세션당 10턴. 세션 시작 일정은 고정하며 다음 턴은 응답 완료 후 Chat 20초·Agent 1초 뒤 전송한다.
- KV 13,713,014,784 bytes, 사용 가능 7,472블록 × 16토큰, 동시 실행 64개, 문맥 16,384토큰. 앱 간 캐시는 분리하고 동일 앱의 세션 간 공유는 허용한다.
- UniCache와 세 ablation은 같은 인스턴스에서 각 1회 최종 측정했다. 매번 서버를 새로 시작하고 예열 후 캐시·정책 상태를 초기화했다. LRU·LFU·FIFO·전체 QuotaServe 값은 보존된 기존 측정 1회씩을 재사용했다.
- UniCache는 [공식 SimpleHYBRID revision bc51340](https://github.com/xsyslab/UniCache/tree/bc51340e3d8a623ecdfc6372ed8b64ec978f1b15)의 Chat·Agent 경로를 V1에 이식했다. 공식 기본 로그정규 CDF(Chat μ=4.77, σ=1.279; Agent μ=1.81, σ=1.092), 최근 500개 적중 관측, 큐 간 감쇠 0.95와 온라인 가중치 규칙을 유지했다. 평가의 고정 요청 간격이나 미래 턴 정보는 정책에 전달하지 않는다. 단일 턴·OPT는 평가 범위에 포함하지 않는다.
- 최종 엔진 commit: `1fc61b39a8f589b107a40d58f52f802c6c00af1e`; 실행 하네스 commit: `737bb995867f77b9ead48c1ab43820949db9f617`. editable 설치의 패키지 버전 문자열은 설치 당시 commit을 나타내므로, 실행 소스는 manifest의 파일 해시와 runtime의 Git revision으로 식별한다.

## 전체 결과

| 정책 | 평균 TTFT (ms) | p95 TTFT (ms) | 적중률 (%) |
| --- | ---: | ---: | ---: |
| LRU | 424.64 | 1,632.36 | 64.638 |
| LFU | 1,763.01 | 6,526.52 | 34.205 |
| FIFO | 1,189.33 | 4,749.14 | 41.553 |
| QuotaServe (전체) | 413.73 | 1,625.53 | 66.098 |
| UniCache | 460.86 | 1,739.69 | 63.108 |
| 유휴 세션 수요 제외 | 408.97 | 1,599.75 | 66.504 |
| 연결 제거 블록 우선 회수 제외 | 402.35 | 1,772.83 | 66.519 |
| 요청 간격 기반 회수 조정 제외 | 762.19 | 3,065.81 | 51.101 |

보존된 전체 QuotaServe 값은 UniCache보다 전체 평균 TTFT가 10.23% 낮고 Chat 적중률은 21.343%p 높았다. Agent 적중률과 p95 TTFT는 UniCache가 더 좋았다. 이 결과는 공식 기본 CDF를 사용한 현재의 고정 간격 입력에 대한 비교다.

![LRU·UniCache·QuotaServe 비교](figures/gpu_unicache_comparison.png)

## 앱별 결과

| 앱 | 정책 | 평균 TTFT (ms) | p95 TTFT (ms) | 적중률 (%) |
| --- | --- | ---: | ---: | ---: |
| Chat | LRU | 557.68 | 2,118.73 | 16.793 |
| Chat | UniCache | 628.77 | 2,604.00 | 5.252 |
| Chat | QuotaServe (전체) | 555.03 | 2,056.87 | 26.595 |
| Chat | 유휴 세션 수요 제외 | 551.75 | 2,482.30 | 24.826 |
| Chat | 연결 제거 블록 우선 회수 제외 | 533.47 | 2,143.84 | 26.539 |
| Chat | 요청 간격 기반 회수 조정 제외 | 942.60 | 3,374.74 | 25.900 |
| Agent | LRU | 358.12 | 1,099.49 | 74.987 |
| Agent | UniCache | 376.91 | 992.93 | 75.622 |
| Agent | QuotaServe (전체) | 343.07 | 1,125.96 | 74.642 |
| Agent | 유휴 세션 수요 제외 | 337.58 | 817.55 | 75.519 |
| Agent | 연결 제거 블록 우선 회수 제외 | 336.79 | 953.91 | 75.166 |
| Agent | 요청 간격 기반 회수 조정 제외 | 671.99 | 2,853.14 | 56.552 |

## Ablation 정의와 관측

- **유휴 세션 수요 제외**: quota 합산에서 대기 중 세션만 제외한다. 세션 수명, 블록 연결, 요청 간격 관측과 기존 대체 수요는 유지한다.
- **연결 제거 블록 우선 회수 제외**: retired 우선 선택 분기만 생략한다. 해당 블록은 일반 회수 후보로 남으며 만료·연결 추적은 유지한다.
- **요청 간격 기반 회수 조정 제외**: quota 초과 후보를 전역 LRU로 바꾸는 guard만 제외한다. quota 계산·retired 우선 회수·만료와 안전한 pressure fallback은 유지한다.

유휴 수요 제외의 전체 평균은 408.97 ms로 전체 구성의 413.73 ms보다 낮았지만, Chat 적중률은 1.769%p 낮고 Chat p95는 2,056.87 ms에서 2,482.30 ms로 높았다. 연결 제거 블록 우선 회수 제외도 전체 평균 402.35 ms로 더 낮았으며, 전체 p95는 1,772.83 ms로 더 높았다. 따라서 모든 기능을 포함한 구성이 모든 지표에서 우세하다는 결과는 아니다.

요청 간격 기반 조정을 제외하면 전체 평균은 762.19 ms로 전체 구성보다 84.23% 높고, Agent 적중률은 74.642%에서 56.552%로 낮았다. 이 입력에서 조정을 제거한 실행의 재사용과 지연이 악화되는 것을 관측했다. 단일 측정과 기존 기준 재사용만으로 효과의 안정성이나 통계적 유의성을 확정하지 않는다.

![QuotaServe ablation 비교](figures/gpu_quotaserve_ablation.png)

## 회수 경로 검증

| 구성 | retired 우선 | 요청 간격 guard | quota 후보 | pressure fallback | 총 회수 |
| --- | ---: | ---: | ---: | ---: | ---: |
| QuotaServe (전체) | 13,866 | 25,598 | 11,466 | 5,222 | 56,152 |
| 유휴 세션 수요 제외 | 18,532 | 29,828 | 5,677 | 1,536 | 55,573 |
| 연결 제거 블록 우선 회수 제외 | 0 | 24,867 | 24,483 | 6,203 | 55,553 |
| 요청 간격 기반 회수 조정 제외 | 12,843 | 0 | 48,451 | 17,495 | 78,789 |

우선 회수 제외의 `quotaserve_retired`와 요청 간격 조정 제외의 `quotaserve_reuse`는 실제로 0이다. 카운터는 회수 시 선택 경로를 나타내며, 그 수만으로 성능 기여를 판단하지 않는다.

## 검증과 해석의 한계

- 원시 요청의 입력·출력 길이와 지표를 재계산해 저장된 요약과 대조했다. 최종 결과 archive, 개별 원시 기록, 설정·로그 16개 파일과 실행 소스 15개 파일의 해시를 검증했다.
- GPU 서버에서 정책·원본 대조·실제 scheduler admission 회귀 테스트 **62개 통과**, 하네스 테스트 **10개 통과**. 원본 대조는 공식 메서드를 실행해 회수 블록·가중치·적중 이력을 비교한다.
- 초기 UniCache 예비 실행은 통계 전달을 prefix 조회에서 실제 scheduler admission 이후로 수정하기 위해 중단했다. 원시 기록은 `gpu_extensions_setup/pilot_unicache_lookup_hook/`에 보존했고 최종 비교에서 제외했다. 성능값을 기준으로 선택한 실행이 아니다.
- 기존 QuotaServe는 같은 입력으로 조정된 기준이다. 초기 보존 메타데이터(`74df299`)에는 두 완료 실행 중 전체 평균 TTFT가 낮은 실행을 보존했다는 선택 이력이 있다. 이번 비교는 모든 정책을 같은 시점에 교차 반복한 실험이나 독립 표본 검증이 아니다.
- 정책별 출력 토큰 ID가 완전히 같지는 않지만 다음 턴 입력에 생성 출력을 넣지 않는다. 고정 입력과 원본 출력 길이를 유지한다.

## 자료

- [전체·앱별 재집계](../004_serving_experiments/results/gpu_extensions_comparison.json)
- [검증 결과](../004_serving_experiments/results/gpu_extensions_validation.json)
- [새 네 정책 실행 명세](../004_serving_experiments/results/gpu_extensions/manifest.json)
- [실제 GPU·모델·패키지·소스 환경](../004_serving_experiments/results/gpu_extensions_setup/runtime.json)
- [배포 명세](../004_serving_experiments/results/gpu_extensions_setup/deployment.json)
- [테스트 로그](../004_serving_experiments/results/gpu_extensions_setup/policy-tests.log)
- [기존 메타데이터 해시 정비 이력](../004_serving_experiments/results/METADATA_PROVENANCE.md)
- [실행·그림 생성 방법](../004_serving_experiments/README.md)

실험 결과 회수 후 사용자의 요청으로 EC2 인스턴스를 실행 상태로 유지하고 자동 정지 예약을 취소했다.
