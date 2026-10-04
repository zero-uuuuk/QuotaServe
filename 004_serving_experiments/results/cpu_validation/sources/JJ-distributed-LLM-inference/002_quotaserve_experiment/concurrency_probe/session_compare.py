"""Paired real CPU serving with explicit session IDs and unchanged replay inputs."""
import argparse
import ast
import asyncio
import json
import os
from pathlib import Path
import re
import time

import cpu


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--sessions',type=int,choices=(30,60),default=60)
    parser.add_argument('--limit',type=int,choices=(4,16),default=16)
    parser.add_argument('--repeats',type=int,default=1)
    parser.add_argument('--policies',nargs='+',choices=cpu.POLICIES,default=cpu.POLICIES)
    parser.add_argument('--trace',type=Path)
    args=parser.parse_args()
    assert args.repeats>0
    root=args.output.resolve()
    root.mkdir(parents=True,exist_ok=False)
    trace=args.trace or cpu.ROOT/f'cpu_trace_{args.sessions}.json'
    rows=json.loads(trace.read_text())
    assert len({(r['app'],r['session']) for r in rows})==args.sessions
    assert len(rows)==5*args.sessions
    plan=json.loads((cpu.EXPERIMENT/'dialogue_workloads/plan.json').read_text())
    assert cpu.digest(Path(plan['model'])/'model.safetensors')==plan['model_sha256']
    plan={**plan,'max_num_seqs':args.limit}
    os.environ['QUOTASERVE_SESSION_IDLE_TTL_S']='60'
    cpu.save(root/'trace.json',rows)
    manifest=dict(status='running',started_at=time.time(),sessions=args.sessions,
        max_num_seqs=args.limit,repeats=args.repeats,policies=args.policies,
        session_idle_prior_s=60,
        session_idle_rule='max(5 s, 3 * EWMA of observed return gap); alpha 0.2; prior 60 s; queued/running sessions never expire',
        demand_rule='Sum of latest per-session observed physical footprints; per-app mean for unobserved sessions; scale only if total exceeds capacity',
        eviction_order='Uncached free blocks; free cached blocks referenced only by expired sessions in LRU order; above-quota LRU; pressure fallback',
        session_metadata='Same explicit session IDs for both policies; no end-of-session or future-turn information',
        input_sha256=cpu.digest(root/'trace.json'),trace_source=str(trace.resolve()),
        plan=plan,runs=[],comparisons=[],
        source_sha256={})
    manifest['workload']=dict(
        sessions_by_app={app:len({r['session'] for r in rows if r['app']==app})
                         for app in ('chat','agent')},
        requests_by_app={app:sum(r['app']==app for r in rows) for app in ('chat','agent')},
        turns_per_session=5,
        arrivals='Fixed session start offsets in trace.json, all within first 20 seconds',
        think_seconds={'chat':20,'agent':1},
        output='Original reference token lengths; generated text not fed to next turn')
    sources=[Path(__file__),Path(cpu.__file__),cpu.EXPERIMENT/'cpu_compare.py',
             cpu.EXPERIMENT/'cpu_workload_compare.py',cpu.VLLM/'vllm/v1/request.py',
             cpu.VLLM/'vllm/v1/core/quota_serve.py',cpu.VLLM/'vllm/v1/core/block_pool.py',
             cpu.VLLM/'vllm/v1/core/sched/scheduler.py']
    for src in sources:
        manifest['source_sha256'][str(src)]=cpu.digest(src)
        dst=root/'sources'/src.resolve().relative_to(cpu.VLLM.parent)
        dst.parent.mkdir(parents=True,exist_ok=True)
        dst.write_bytes(src.read_bytes())
    cpu.save(root/'manifest.json',manifest)
    try:
        for repeat in range(args.repeats):
            pair={}
            for policy in (cpu.POLICIES if repeat%2==0 else cpu.POLICIES[::-1]):
                if policy not in args.policies:
                    continue
                folder=root/f'r{repeat}_{policy}'
                folder.mkdir()
                with cpu.serve(policy,plan,cpu.PORT,folder/'server.log') as command:
                    before=cpu.fetch_evictions(f'http://127.0.0.1:{cpu.PORT}',policy)
                    records,elapsed,observed=asyncio.run(
                        cpu.replay(rows,policy,folder,session_ids=True))
                    time.sleep(6)
                    after=cpu.fetch_evictions(f'http://127.0.0.1:{cpu.PORT}',policy)
                    evictions={key:after.get(key,0)-before.get(key,0)
                               for key in after.keys()|before.keys()}
                    assert all(value>=0 for value in evictions.values())
                    log=(folder/'server.log').read_text()
                    counts=[ast.literal_eval(x) for x in re.findall(r'sessions=(\{[^\n]*?\}) blocks=',log)]
                    quota_lines=[s for s in log.splitlines() if 'QuotaServe' in s and 'quotas:' in s]
                    if policy=='quotaserve':
                        assert counts,'Session-aware policy was not observed in server logs'
                        assert 1<max(sum(c.values()) for c in counts)<=args.sessions
                        assert all(max(c.get(app,0) for c in counts)>1 for app in ('chat','agent'))
                    result=dict(repeat=repeat,policy=policy,elapsed_s=elapsed,
                        summary={app:cpu.summarize([r for r in records if app=='all' or r['app']==app])
                                 for app in ('all','chat','agent')},
                        observed=observed,evictions=evictions,command=command,
                        max_logged_session_counts={app:max((c.get(app,0) for c in counts),default=0)
                                                   for app in ('chat','agent')},
                        final_quota_log_lines=quota_lines[-5:])
                    cpu.save(folder/'summary.json',result)
                    manifest['runs'].append(result)
                    cpu.save(root/'manifest.json',manifest)
                    pair[policy]={ (r['app'],r['session'],r['turn']):r for r in records }
                    print('COMPLETE',repeat,policy,json.dumps(result['summary']),flush=True)
            if len(pair)!=2:
                continue
            assert pair['lru'].keys()==pair['quotaserve'].keys()
            comparison=dict(repeat=repeat,paired_requests=len(pair['lru']),
                output_token_mismatches=sum(pair['lru'][k]['output_token_ids']!=pair['quotaserve'][k]['output_token_ids']
                                            for k in pair['lru']),apps={})
            for app in ('all','chat','agent'):
                values={p:cpu.summarize([r for r in records.values() if app=='all' or r['app']==app])
                        for p,records in pair.items()}
                l,q=values['lru'],values['quotaserve']
                comparison['apps'][app]=dict(**values,
                    ttft_reduction_pct=100*(1-q['ttft_ms_mean']/l['ttft_ms_mean']),
                    hit_gain_pp=100*(q['cache_hit_rate']-l['cache_hit_rate']))
            manifest['comparisons'].append(comparison)
            cpu.save(root/'manifest.json',manifest)
            print('PAIRED',json.dumps(comparison),flush=True)
        manifest['status']='complete'
    except BaseException as error:
        manifest['status']='failed';manifest['error']=repr(error)
        raise
    finally:
        cpu.save(root/'manifest.json',manifest)


if __name__=='__main__':
    main()
