<div align="center">

# QuotaServe

**클라우드 GPU에서의 LLM 서빙 연구 · 한양대학교 졸업 프로젝트**

_Hanyang University · Data Science · 2026_

[![브랜치](https://img.shields.io/badge/branch-research%2FQuotaServe-blue?style=flat-square&logo=git)](https://github.com/zero-uuuuk/QuotaServe/tree/research/QuotaServe)
[![vLLM 포크](https://img.shields.io/badge/based%20on-vLLM-6c47ff?style=flat-square&logo=pytorch)](https://github.com/zero-uuuuk/vllm)
[![GPU 평가 환경](https://img.shields.io/badge/evaluation-NVIDIA%20A10G-orange?style=flat-square)](002_serving_experiments/README.md#gpu-환경-준비)

</div>

---

## 프로젝트

Chat과 Agent가 같은 LLM 서버에서 KV 캐시를 공유할 때 발생하는 간섭을 연구한다. QuotaServe는 세션별 KV 사용량으로 앱별 quota를 계산하고, 관측한 요청 간격을 바탕으로 유휴 세션의 만료 시점을 조정한다.

## 디렉토리

```text
QuotaServe/
├── README.md
├── requirements.txt
├── 001_request_timing/       # Chat 후속 요청 대기와 Agent 도구 실행 시간
├── 002_serving_experiments/  # 공용 vLLM 재생 코드와 입력
├── 003_baseline_comparison/  # A10G에서 LRU·LFU·FIFO·UniCache·QuotaServe 비교
├── 004_ablation_study/       # QuotaServe 구성 요소 제거 실험
└── docs/
    ├── 01_ksc/               # KSC 논문과 그림
    └── 02_undergraduate/     # 학부 발표 자료와 그림
```

`001`–`004`의 실행 진입점은 각 디렉토리의 `scripts/runner.py`다. `003`과 `004`는 `002`의 공용 코드와 재생 입력을 사용한다. 측정 기록과 그림은 각 평가의 `results/`에 저장한다. [001 요청 시간](001_request_timing/README.md) · [002 공용 vLLM 재생](002_serving_experiments/README.md) · [003 정책 비교](003_baseline_comparison/README.md) · [004 Ablation](004_ablation_study/README.md)

## 환경

두 저장소를 같은 상위 디렉토리에 둔다. vLLM 포크에 캐시 정책 구현이 있고, QuotaServe에서 실험을 실행한다. [vLLM 포크](https://github.com/zero-uuuuk/vllm) · [GPU 실험 준비](002_serving_experiments/README.md#gpu-환경-준비)

```text
workspace/
├── QuotaServe/
├── vllm/
└── .models/
```

QuotaServe 루트에서 분석 환경을 만들고 저장된 결과를 집계한다.

```sh
uv venv --python 3.12
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python 003_baseline_comparison/scripts/runner.py analyze
.venv/bin/python 004_ablation_study/scripts/runner.py analyze
```

## 제출 및 발표 자료

- [KSC 논문 PDF](docs/01_ksc/paper/KSC2026_246_장영욱_정유진_출판용.pdf) · [KSC 논문 Markdown](docs/01_ksc/paper/KSC2026_246_장영욱_정유진_출판용.md)
- [학부 포스터 PDF](docs/02_undergraduate/poster/QUOTASERVE_POSTER.pdf) · [PNG 미리보기](docs/02_undergraduate/poster/QUOTASERVE_POSTER.png) · [학부 최종 보고서 PDF (한글)](docs/02_undergraduate/paper/QUOTASERVE_PAPER_KR.pdf) · [영문](docs/02_undergraduate/paper/QUOTASERVE_PAPER_EN.pdf)

## 저자

| 이름 | GitHub |
| --- | --- |
| 장영욱 | [@zero-uuuuk](https://github.com/zero-uuuuk) |
| 정유진 | [@yvz1225](https://github.com/yvz1225) |
