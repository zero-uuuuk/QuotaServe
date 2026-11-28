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

```text
QuotaServe/
├── README.md                         # 프로젝트와 실행 구조 안내
├── requirements.txt                  # 데이터 분석·그림 생성 의존성
├── 001_request_timing/               # Chat 대기·Agent 도구 실행 시간
├── 002_serving_experiments/          # 다중 세션 GPU 실험 코드와 원자료
├── 003_baseline_comparison/         # LRU·LFU·FIFO·UniCache 정책 비교
├── 004_ablation_study/              # QuotaServe 구성 요소 제거 실험
└── docs/
    ├── 01_ksc/                       # KSC 학회 최종 제출본과 그림
    └── 02_undergraduate/             # 학부 발표회 포스터용 그림과 이전 원고
```

`001`과 `002`는 `runner.py`로 실행하며, 연결된 코드는 각 디렉토리의 `scripts/`에 있다. `003`과 `004`에서는 각각 비교군과 Ablation 결과를 재집계한다. 두 평가 모두 `002`의 GPU 실험 원자료를 사용한다.

- [001: 대기 시간 분석](001_request_timing/README.md)
- [002: 서빙 실험](002_serving_experiments/README.md)
- [003: 비교군 평가](003_baseline_comparison/README.md)
- [004: Ablation Study](004_ablation_study/README.md)

## 제출 및 발표 자료

두 자료 폴더는 원고를 `paper/`, 그림을 `figures/`, 포스터를 `poster/`에 둔다.

1. **KSC 학회 제출용** · [최종 제출본 PDF](docs/01_ksc/paper/KSC2026_246_장영욱_정유진_출판용.pdf) · [최종 제출본 Markdown](docs/01_ksc/paper/KSC2026_246_장영욱_정유진_출판용.md)
2. **학부 논문 발표회용** · [포스터용 그림](docs/02_undergraduate/figures/) · [이전 상세 원고](docs/02_undergraduate/paper/QUOTASERVE_PAPER.md)

포스터의 설계와 평가 수치는 KSC 최종 제출본을 기준으로 한다. 포스터용 그림에는 캐시 간섭 예시, 대기 시간 배경 자료, KSC 구성의 개요와 ablation 결과가 있다.

## 공통 실행 방식

이 저장소 루트에서 실행한다. 하위 작업의 인자는 명령 뒤에 전달하며, 선택한 Python 환경으로 해당 스크립트가 실행된다.

```sh
.venv/bin/python 001_request_timing/runner.py --help
.venv/bin/python 001_request_timing/runner.py plot
.venv/bin/python 002_serving_experiments/runner.py test
```

`002`의 새 서빙 실험은 `runner.py run --output <새 결과 경로>`로 실행한다.

## GPU 실험

[KSC 최종 평가](docs/01_ksc/paper/KSC2026_246_장영욱_정유진_출판용.md#4-평가)는 A10G에서 Llama-3.2-3B-Instruct를 서빙하며 Chat 60세션과 Agent 120세션을 세션당 10턴씩 재생한 결과다. 동시 실행 한도는 64개이고 응답 완료 후 Chat은 20초, Agent는 1초를 기다린다. LRU·LFU·FIFO·UniCache·QuotaServe를 각 1회 측정했다.

- 동일한 입력·KV 용량으로 측정한 정책별 요청 원자료, 서버 로그, 실행 명세와 소스 파일 해시를 보존한다.
- 전체 평균 TTFT는 LRU 424.64 ms에서 QuotaServe 402.35 ms로, 캐시 적중률은 64.638%에서 66.519%로 변했다.
- 새 GPU 측정과 입력 준비는 [002 서빙 실험](002_serving_experiments/README.md), 저장된 결과의 재집계는 [003 비교군 평가](003_baseline_comparison/README.md#재집계)와 [004 Ablation Study](004_ablation_study/README.md#재집계)에 정리했다.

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
