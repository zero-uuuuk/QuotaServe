# 002. 워크로드 특성 분석

ShareGPT의 Chat 대화와 Terminal-Bench의 Agent 작업 이력을 공통 형식으로 정규화하고, 입력 토큰 길이와 접두부 재사용을 분석한다. 정규화된 원본 메시지와 응답은 [004 서빙 실험](../004_serving_experiments/README.md)의 입력으로도 사용한다.

## 파일 구조

```text
002_workload_characteristics/
├── README.md                    # 워크로드 구성, 측정 조건과 실행 방법
├── runner.py                    # benchmark / plot 실행 진입점
├── config.yaml                  # 데이터, 토크나이저, 서버와 전송 설정
├── scripts/
│   ├── benchmark.py             # 입력 준비 → 요청 전송 → 결과 집계
│   ├── dataset.py               # ShareGPT·Terminal-Bench 수집과 정규화
│   ├── tokenizer.py             # 대화 템플릿 적용과 토큰 길이 계산
│   ├── vllm_benchmark.py        # 특성 측정용 요청 전송
│   ├── summary.py               # 길이, 적중률과 지연 집계
│   └── plot.py                  # Figure 3 생성
└── workloads/
    └── tokenized_workloads.jsonl # 앱별 100세션·1,000요청의 메시지와 응답
```

## 측정 조건

사전 토큰 길이는 Llama-3.2-3B-Instruct의 토크나이저로 계산하였다. 이 디렉토리의 특성 측정 설정은 평균 초당 5개 요청의 포아송 도착, Chat 3초·Agent 1초 대기, 최대 동시 요청 32개, 최대 출력 1토큰이다. 004의 GPU 정책 비교에서는 Llama-3.2-3B-Instruct와 원본 응답 길이를 사용하며, Chat 60세션·Agent 120세션에 Chat 20초·Agent 1초 대기를 적용한다.

Figure 3의 입력 길이는 저장된 JSONL에서 계산한다. 적중률 70.7%와 75.8%는 기존 그림에 기록된 값이며, 요청별 적중 로그가 없어 재집계할 수 없다. 해당 적중률은 요청별 비율의 산술평균으로, 004의 전체 입력 토큰 대비 재사용 토큰 비율과 구분된다.

## 실행

아래 명령은 연구 저장소 `JJ-distributed-LLM-inference/`에서 실행한다. 서버 주소와 모델은 `config.yaml`에서 설정하며, `runner.py`는 서버를 직접 시작하지 않는다.

```sh
.venv/bin/python 002_workload_characteristics/runner.py benchmark --workload chat
.venv/bin/python 002_workload_characteristics/runner.py benchmark --workload agent
.venv/bin/python 002_workload_characteristics/runner.py plot
```

저장된 입력을 보존하려면, 새 데이터를 만들 때에는 별도 설정 파일의 `output`을 새 경로로 지정한다. Figure 3 재생성에는 서버가 필요하지 않다.
