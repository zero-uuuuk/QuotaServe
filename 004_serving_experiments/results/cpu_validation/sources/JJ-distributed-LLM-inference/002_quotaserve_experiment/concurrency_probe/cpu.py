"""Actual CPU serving: session-count x execution-limit probe, without paper edits."""
import asyncio
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import random
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
EXPERIMENT = ROOT.parent
sys.path.insert(0, str(EXPERIMENT))
from cpu_compare import complete, summarize, VLLM
from cpu_workload_compare import serve, digest
from scripts.metrics import fetch_evictions

PORT = 8146
POLICIES = ['lru', 'quotaserve']
GAUGES = ['vllm:num_requests_running', 'vllm:num_requests_waiting',
          'vllm:kv_cache_usage_perc', 'vllm:num_preemptions_total']


def save(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, indent=2))
    temporary.replace(path)


def get_metrics():
    with urlopen(f'http://127.0.0.1:{PORT}/metrics', timeout=10) as response:
        body = response.read().decode()
    values = {name: 0. for name in GAUGES}
    seen = set()
    for line in body.splitlines():
        for name in GAUGES:
            if line.startswith(name + '{') or line.startswith(name + ' '):
                values[name] += float(line.rsplit(' ', 1)[1])
                seen.add(name)
    assert set(GAUGES[:3]) <= seen
    return values


async def replay(rows, policy, output, *, session_ids=False):
    sessions = defaultdict(list)
    for row in rows:
        sessions[row['app'], row['session']].append(row)
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=len(sessions) + 4))
    states = {key: 'not_started' for key in sessions}
    footprint = {key: 0 for key in sessions}
    records, samples = [], []
    start = time.perf_counter()
    done = False

    async def monitor():
        with (output / 'metrics.jsonl').open('w') as file:
            while not done:
                try:
                    values = await asyncio.to_thread(get_metrics)
                    sample = dict(at_s=time.perf_counter()-start, server=values, apps={})
                    for app in ('chat', 'agent'):
                        keys = [k for k in sessions if k[0] == app]
                        sample['apps'][app] = {
                            status: sum(states[k] == status for k in keys)
                            for status in ('not_started', 'inflight', 'thinking', 'finished')}
                        sample['apps'][app]['thinking_footprint_blocks_upper_bound'] = sum(
                            footprint[k] for k in keys if states[k] == 'thinking')
                    samples.append(sample)
                    file.write(json.dumps(sample) + '\n'); file.flush()
                except Exception as error:
                    file.write(json.dumps(dict(at_s=time.perf_counter()-start, error=repr(error)))+'\n')
                    file.flush()
                await asyncio.sleep(1)

    async def session(key, requests, file):
        await asyncio.sleep(max(0, start + requests[0]['session_start_s'] - time.perf_counter()))
        end = None
        for index, row in enumerate(requests):
            if end is not None:
                await asyncio.sleep(max(0, end + (20 if key[0] == 'chat' else 1) - time.perf_counter()))
            sent = time.perf_counter()
            states[key] = 'inflight'
            measured = await asyncio.to_thread(
                complete, PORT, row['app'], row['tokens'], row['max_tokens'], 1800,
                session_id=row['session'] if session_ids else None)
            finished = time.perf_counter()
            record = dict(**measured, session=row['session'], request_id=row['request_id'], turn=row['turn'],
                          policy=policy, sent_at_s=sent-start, completed_at_s=finished-start,
                          actual_think_s=None if end is None else sent-end)
            assert record['prompt_tokens'] == len(row['tokens'])
            assert record['completion_tokens'] == row['max_tokens']
            assert len(record['output_token_ids']) == row['max_tokens']
            assert 0 <= record['cached_tokens'] <= record['prompt_tokens']
            assert math.isfinite(record['ttft_ms']) and record['ttft_ms'] > 0
            if end is not None:
                assert record['actual_think_s'] >= (20 if key[0] == 'chat' else 1) - .001
            records.append(record)
            file.write(json.dumps(record) + '\n'); file.flush()
            footprint[key] = math.ceil((record['prompt_tokens'] + record['completion_tokens']) / 16)
            states[key] = 'thinking' if index + 1 < len(requests) else 'finished'
            end = finished
            if len(records) % 10 == 0:
                print(output.name, policy, len(records), '/', len(rows), 'elapsed', round(end-start), flush=True)

    monitor_task = asyncio.create_task(monitor())
    try:
        with (output / 'requests.jsonl').open('w') as file:
            await asyncio.gather(*(session(k, r, file) for k, r in sessions.items()))
    finally:
        done = True
        await monitor_task
    elapsed = time.perf_counter() - start
    assert len(records) == len(rows) and samples
    observed = dict(
        max_server_running=max(s['server'][GAUGES[0]] for s in samples),
        max_server_waiting=max(s['server'][GAUGES[1]] for s in samples),
        max_active_kv_fraction=max(s['server'][GAUGES[2]] for s in samples),
        sampled_mean_server_running=sum(s['server'][GAUGES[0]] for s in samples)/len(samples),
        apps={app: dict(max_thinking_sessions=max(s['apps'][app]['thinking'] for s in samples),
                       max_thinking_footprint_blocks_upper_bound=max(s['apps'][app]['thinking_footprint_blocks_upper_bound'] for s in samples))
              for app in ('chat', 'agent')},
        metric_samples=len(samples))
    return records, elapsed, observed


def main():
    traces = EXPERIMENT / 'dialogue_workloads'
    plan = json.loads((traces/'plan.json').read_text())
    assert digest(Path(plan['model'])/'model.safetensors') == plan['model_sha256']
    groups = defaultdict(list)
    for trial in (1, 2):
        f = traces/f'trace_{trial}.json'
        assert digest(f) == plan['trace_sha256'][str(trial)]
        for row in json.loads(f.read_text()):
            if row['turn'] < 5:
                groups[trial, row['app'], row['session']].append(row)
    rng = random.Random(20261004)
    starts = {key: rng.uniform(0, 20) for key in sorted(groups)}
    workloads = {}
    for count in (30, 60):
        rows = []
        for key, requests in groups.items():
            if count == 30 and key[0] != 1:
                continue
            rows.extend({**r, 'session_start_s': starts[key]} for r in requests)
        workloads[count] = rows
        assert len(rows) == count*5
        assert len({(r['app'], r['session']) for r in rows}) == count
        save(ROOT/f'cpu_trace_{count}.json', rows)
    cases = [(30, 4), (30, 16), (60, 4), (60, 16)]
    manifest_path = ROOT/'cpu_manifest.json'
    manifest = dict(status='running', started_at=time.time(),
        model=plan['model'], model_sha256=plan['model_sha256'],
        plan=dict(session_counts=[30,60], max_num_seqs=[4,16], turns_per_session=5,
                  chat_agent_session_ratio='1:2', session_starts='fixed uniform offsets in [0,20] s; seed 20261004',
                  think_s=dict(chat=20,agent=1), usable_blocks=1728, block_tokens=16,
                  threads=4, max_batched_tokens=1024,
                  output='original reference token length, ignore_eos; original inputs, not generated feedback',
                  repeats=1, scope='exploratory factorial probe; no statistical superiority claim'),
        source_sha256={}, runs=[])
    for f in [Path(__file__), EXPERIMENT/'cpu_compare.py', EXPERIMENT/'cpu_workload_compare.py',
              EXPERIMENT/'scripts/metrics.py', VLLM/'vllm/v1/core/quota_serve.py',
              VLLM/'vllm/v1/core/block_pool.py', VLLM/'vllm/v1/core/sched/scheduler.py']:
        manifest['source_sha256'][str(f)] = digest(f)
        dest = ROOT/'sources'/f.relative_to(VLLM.parent)
        dest.parent.mkdir(parents=True, exist_ok=True); dest.write_bytes(f.read_bytes())
    save(manifest_path, manifest)
    try:
        for case_index, (count, limit) in enumerate(cases):
            for policy in (POLICIES if case_index % 2 == 0 else POLICIES[::-1]):
                output = ROOT/f'cpu_s{count}_c{limit}_{policy}'
                output.mkdir(exist_ok=False)
                configured = {**plan, 'max_num_seqs': limit}
                with serve(policy, configured, PORT, output/'server.log') as command:
                    before = fetch_evictions(f'http://127.0.0.1:{PORT}', policy)
                    get_metrics()
                    records, elapsed, observed = asyncio.run(replay(workloads[count], policy, output))
                    time.sleep(6)
                    after = fetch_evictions(f'http://127.0.0.1:{PORT}', policy)
                    evictions = {key:after.get(key,0)-before.get(key,0) for key in after.keys()|before.keys()}
                    assert all(v >= 0 for v in evictions.values())
                    log = (output/'server.log').read_text(errors='replace')
                    quota_changes = [line for line in log.splitlines() if 'mean-demand quotas:' in line]
                    result = dict(sessions=count, max_num_seqs=limit, policy=policy, elapsed_s=elapsed,
                                  summary={app:summarize([r for r in records if app=='all' or r['app']==app])
                                           for app in ('all','chat','agent')},
                                  observed=observed, evictions=evictions, command=command,
                                  quota_log_lines=quota_changes)
                    save(output/'summary.json', result)
                    manifest['runs'].append(result); save(manifest_path,manifest)
                    print('COMPLETE',count,limit,policy,json.dumps(result['summary']),flush=True)
        # Input schedules are shared; deterministic token outputs need verification, not an assumption.
        pairs=[]
        for count,limit in cases:
            records={}
            for policy in POLICIES:
                records[policy]={(r['app'],r['session'],r['turn']):r for r in
                    map(json.loads,(ROOT/f'cpu_s{count}_c{limit}_{policy}'/'requests.jsonl').read_text().splitlines())}
            assert records['lru'].keys()==records['quotaserve'].keys()
            mismatch=sum(records['lru'][k]['output_token_ids']!=records['quotaserve'][k]['output_token_ids'] for k in records['lru'])
            pairs.append(dict(sessions=count,max_num_seqs=limit,paired_requests=len(records['lru']),
                              output_token_mismatches=mismatch))
        manifest['integrity']=pairs
        manifest['status']='complete'
    except BaseException as error:
        manifest['status']='failed';manifest['error']=repr(error)
        raise
    finally:
        save(manifest_path,manifest)


if __name__=='__main__':
    main()
