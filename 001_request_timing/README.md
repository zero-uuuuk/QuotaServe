# 001. Chat과 Agent의 대기 시간 분석

Chat의 후속 요청 대기 시간과 Agent의 도구 실행 시간을 정리하여 논문 Figure 2를 생성한다.

## 파일 구조

```text
001_request_timing/
├── README.md                    # 분석 목적, 데이터 출처와 재현 방법
├── runner.py                    # analyze / plot 실행 진입점
├── scripts/
│   ├── analyze_burstgpt.py       # Chat의 응답 완료 → 후속 요청 간격 집계
│   └── plot.py                  # Chat 대기와 Agent 도구 실행 시간 비교 그림
├── burstgpt_summary.json         # BurstGPT 집계값, 필터 조건과 원본 해시
└── figure_values.json            # Figure 2에 사용한 값과 출처
```

## 분석 결과

이 그림은 Chat의 후속 요청 대기와 Agent의 도구 실행이라는 서로 다른 과정의 시간 규모를 비교한다. 애플리케이션 유형이 대기 시간 차이의 원인임을 입증하거나, 벤치마크에서 사용하는 고정 think time의 타당성을 검증하는 자료는 아니다.

| 워크로드 | 측정 항목 | 중앙값 | 90백분위수(p90) | 출처 |
| --- | --- | ---: | ---: | --- |
| Chat | 이전 응답 완료부터 다음 요청 전송까지의 시간 | 125초 | 2,218초 | BurstGPT v2.0의 `BurstGPT_3.csv` 직접 분석 |
| Agent | 0보다 큰 개별 도구 실행 시간 | 0.3초 | 13.6초 | TraceLab v1의 Table 7, “Per individual latency” |

## 데이터 출처와 집계 방법

### Chat

35,213개 세션에서 같은 세션·모델에 속하는 연속된 성공 요청 쌍 171,431개를 집계하였다. 실패한 요청도 시간순 정렬에 포함한 뒤 집계 대상을 선별하며, 유효하지 않거나 처리 시간이 겹치는 쌍, 대응 관계가 모호한 쌍은 제외한다. 대기 시간이 0인 경우와 긴 양의 대기 시간도 자르지 않고 포함한다. 원본 해시, 집계 건수와 필터 조건은 `burstgpt_summary.json`에 기록되어 있다.

원본 자료는 [BurstGPT v2.0 배포 페이지](https://github.com/HPMLL/BurstGPT/releases/tag/v2.0)와 [데이터 스키마](https://github.com/HPMLL/BurstGPT#schema)에서 확인할 수 있다.

### Agent

논문에 반올림하여 제시된 분위수를 옮겨 사용했으며, 원자료에서 별도로 재계산하지 않았다. 이 값은 TraceLab v1 논문에서 분석한 Claude Code와 Codex 관측을 합산한 것으로, 계속 갱신되는 웹사이트의 최신 집계값과는 구분된다.

TraceLab의 도구 실행 시간은 내부 실행 시간이 제공되면 해당 값을 사용하고, 없으면 외부에서 관측한 경과 시간을 사용한다. 따라서 요청 조율이나 병렬 도구 실행 등이 포함될 수 있는 응답 완료부터 다음 호출까지의 전체 간격과는 다르다. 출처는 arXiv 사전 공개 논문이며, 학회 게재가 확인된 자료로 표기하지 않는다.

자세한 내용은 [TraceLab v1 논문의 §4.4와 Table 7](https://arxiv.org/html/2606.30560v1), [데이터 형식](https://github.com/uw-syfi/TraceLab#-data-format)을 참고한다.

## 그림 해석

마커는 중앙값과 p90을 나타내고, 두 점을 잇는 선은 해당 분위수 사이의 범위를 나타낸다. 신뢰구간이나 분포를 추정한 곡선은 아니다.

이 그림을 KV 캐시의 재사용 간격을 측정한 결과로 해석해서는 안 된다. BurstGPT에는 접두부 재사용을 확인하는 데 필요한 프롬프트·캐시 카운터가 없으며, TraceLab의 값은 개별 도구의 실행 시간을 나타낸다.

## 실행 방법

연구 저장소 루트인 `JJ-distributed-LLM-inference/`에서 분석용 환경의 Python(`.venv/bin/python`)으로 실행한다.

```bash
curl -fL https://github.com/HPMLL/BurstGPT/releases/download/v2.0/BurstGPT_3.csv -o /tmp/BurstGPT_3.csv
.venv/bin/python 001_request_timing/runner.py analyze /tmp/BurstGPT_3.csv
.venv/bin/python 001_request_timing/runner.py plot
```

`analyze`는 Chat의 대기 시간을 집계하며, 이 디렉토리에 `gap_cdf.csv`, `daily_summary.csv`, `burstgpt_gap_cdf.{png,svg}`도 생성한다.

`plot`은 저장된 Chat 집계값과 출처가 명시된 Agent 수치를 읽어 Figure 2를 생성한다. 출력 파일은 `figure_values.json`과 `docs/figures/002_waiting_time.{png,svg}`다.
