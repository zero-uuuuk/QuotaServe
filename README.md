<div align="center">

# QuotaServe

**클라우드 GPU 클러스터에서의 LLM 서빙 연구 · 한양대학교 졸업 프로젝트**

_Hanyang University · Data Science · 2026_

[![Branch](https://img.shields.io/badge/branch-research%2FQuotaServe-blue?style=flat-square&logo=git)](https://github.com/zero-uuuuk/QuotaServe/tree/research/QuotaServe)
[![vLLM](https://img.shields.io/badge/based%20on-vLLM-6c47ff?style=flat-square&logo=pytorch)](https://github.com/zero-uuuuk/vllm)
[![Status](https://img.shields.io/badge/status-In%20Progress-orange?style=flat-square)](#)

</div>

---

## QuotaServe

Chat과 Agent가 하나의 LLM 서빙 인스턴스에서 KV 캐시를 공유할 때의 간섭을 연구한다. QuotaServe는 추적 중인 세션들의 최근 KV footprint를 합산하여 앱별 quota를 계산하고, 관측한 think time으로 idle timeout을 갱신한다.

## 디렉토리

번호는 논문에서 근거를 제시하는 순서를 따른다. Figure 번호와는 별개이다.

```text
QuotaServe/
├── README.md                         # 프로젝트와 실행 구조 안내
├── requirements.txt                  # 데이터 분석·그림 생성 의존성
├── 001_request_timing/               # Chat 대기·Agent 도구 실행 시간 → Figure 2
├── 002_workload_characteristics/     # 입력 길이·접두부 재사용 특성 → Figure 3
├── 003_instance_sharing/             # 캐시 재사용·부하 분산 시뮬레이션 → Figure 4
├── 004_serving_experiments/          # 다중 세션 GPU 실행과 네 회수 정책 비교
└── docs/
    ├── QUOTASERVE_PAPER.md            # 논문 본문과 참고 문헌
    ├── figures/                      # 논문의 최종 PNG·SVG
    └── figure_sources/               # 캐시 간섭·QuotaServe 구조 개념도 소스
```

각 `00N` 디렉토리는 `runner.py`를 실행 진입점으로 사용하며, 연결된 실행 코드는 `scripts/`에 모은다. 데이터·설정·결과는 각 디렉토리에서 별도로 관리한다. 파일별 역할과 실행 방법은 아래 README에 정리되어 있다.

- [001: 대기 시간 분석](001_request_timing/README.md)
- [002: 워크로드 특성 분석](002_workload_characteristics/README.md)
- [003: 인스턴스 공유 분석](003_instance_sharing/README.md)
- [004: 서빙 실험](004_serving_experiments/README.md)

`docs/figures/`에는 논문에 사용하는 최종 PNG·SVG를 둔다. 데이터 분석 및 결과 그림을 생성하는 코드는 각 분석·실험 디렉토리에 둔다. 개념도 소스는 `docs/figure_sources/`에 둔다.

## 공통 실행 방식

이 저장소 루트에서 실행한다. 하위 작업의 인자는 명령 뒤에 전달하며, 선택한 Python 환경으로 해당 스크립트가 실행된다.

```sh
.venv/bin/python 001_request_timing/runner.py --help
.venv/bin/python 001_request_timing/runner.py plot
.venv/bin/python 002_workload_characteristics/runner.py benchmark --workload chat
.venv/bin/python 003_instance_sharing/runner.py simulate
../vllm/.venv/bin/python 004_serving_experiments/runner.py analyze
```

`benchmark`는 설정된 vLLM 서버가 필요하다. `004`의 새 서빙 실험은 `runner.py run --output <새 결과 경로>`로 실행한다.

## GPU 실험

[GPU 비교 결과](004_serving_experiments/results/gpu_comparison.md)는 A10G에서 Llama-3.2-3B-Instruct를 서빙하며 Chat 60세션과 Agent 120세션을 세션당 10턴씩 재생한 결과다. 동시 실행 한도는 64개이고 응답 완료 후 Chat은 20초, Agent는 1초를 기다린다. LRU·LFU·FIFO·최종 QuotaServe를 각 1회 측정했다.

- 동일한 입력·KV 용량으로 측정한 기준 정책과 최종 QuotaServe의 요청 원자료, 서버 로그, 실행 명세와 소스 파일 해시를 보존한다.
- 전체 평균 TTFT는 LRU 424.64ms에서 QuotaServe 413.73ms로, 캐시 적중률은 64.638%에서 66.098%로 변했다. 앱별 결과는 결과 요약에 명시한다.
- 실행·입력 준비·재집계 방법은 [실험 README](004_serving_experiments/README.md)를 따른다.
- [UniCache 비교 및 세 가지 ablation 추가 평가](docs/UNICACHE_ABLATION_EVALUATION.md)는 기존 기준 결과를 재사용한 서울 온디맨드 g5.xlarge의 추가 측정이다. 결과·그림·한계는 별도 보고서에 정리했다.
- [현재 QuotaServe 기준의 두 ablation](docs/NO_RETIRED_ABLATION_EVALUATION.md)은 우선 회수가 없는 기존 기준값과, 여기서 유휴 수요 또는 요청 간격 guard만 제외한 두 새 측정값을 비교한다.

## 저장소와 환경

```text
workspace/
├── vllm/                        # 수정한 vLLM의 독립 Git 저장소
├── .models/                     # 로컬 모델
└── QuotaServe/                  # 분석·실험·논문 저장소
```

정책 구현은 [vLLM 저장소](https://github.com/zero-uuuuk/vllm)에서 관리한다. 두 저장소를 같은 상위 디렉토리에 둔다. 서버 실행과 입력 준비에는 `vllm/.venv/bin/python`을, 데이터 분석과 그림 생성에는 이 저장소의 `.venv/bin/python`을 사용한다. 분석 의존성은 [requirements.txt](requirements.txt)에 정리되어 있다. `.venv`와 모델은 Git에 포함하지 않는다.

## 저자

| 이름 | GitHub |
| --- | --- |
| 장영욱 | [@zero-uuuuk](https://github.com/zero-uuuuk) |
| 정유진 | [@yvz1225](https://github.com/yvz1225) |
