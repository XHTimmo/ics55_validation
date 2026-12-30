"""Compare current checkout with the latest standard runs. Never promote smoke or mutation runs."""
import argparse
import html
import json
from pathlib import Path
from validate import IPS, ROOT, digest, dump, git, replay, require, spec
from audit import audit


def collect(ip):
    dut=ROOT.parent/('ics55_ecos_'+ip)
    s=spec(ip)
    found=sorted((ROOT/'runs'/ip).glob('*/run.json'),reverse=True)
    output=dict(ip=ip,revision=git(dut,'rev-parse','HEAD'),electrical='NOT_RUN',
                spec=s['version'],spec_sha256=digest(ROOT/'specs'/f'{ip}.json'))
    try:
        for path in found:
            meta=json.loads(path.read_text())
            if meta['suite']!='standard': continue
            require(meta['ip']==ip and meta['dut_revision']==output['revision'],'DUT revision changed')
            require(not meta['netlist_modified'] and meta['netlist_sha256']==digest(dut/'views'/(s['top']+'.sp')),'DUT netlist changed')
            result=replay(path.parent)
            output.update(electrical=result['status'],cases=result['cases'],failed=result['failed'],
                          records=len(result['records']),extrema=result['extrema'],warnings=result['warnings'],
                          run=path.parent.name,validator=meta['validation_revision'],
                          evidence_sha256=digest(path.parent/'manifest.json'))
            break
    except (OSError,ValueError,KeyError,TypeError) as error:
        output.update(electrical='ERROR',reason=str(error))
    output.update(audit(ROOT.parent,ip))
    states=[output['electrical'],output['physical']['status'],output['waveforms']['status']]
    output['gate']=next((v for v in ('ERROR','FAIL','BLOCKED','NOT_RUN') if v in states),'PASS')
    return output


def render(items):
    page=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ICS55 独立验收</title><style>
body{max-width:1080px;margin:auto;padding:3vw;font:16px/1.6 system-ui;color:#19354a;background:#f3f6f7}
small{letter-spacing:.14em;color:#12635a}h1{margin:8px 0}article{background:white;border-top:4px solid #22596b;padding:1.2em;margin:1.5em 0;overflow:auto}
table{border-collapse:collapse;width:100%;text-align:right;font-variant-numeric:tabular-nums}th,td{border-bottom:1px solid #d6e2e6;padding:.55em;white-space:nowrap}td:first-child,th:first-child{text-align:left}
.PASS{color:#006756}.FAIL,.ERROR{color:#ae2537}.BLOCKED,.NOT_RUN{color:#995000}code{font-size:.9em}details{margin-top:.8em}</style>
<small>A-IP / ICS55</small><h1>模拟 IP 独立验收</h1><p>范围包括原理图前仿、历史波形复算与本地物理记录核对。未覆盖工艺签核。缺少证据或 ERC 未关闭时禁止放行。</p>
<article><table><tr><th>IP</th><th>独立前仿</th><th>复算</th><th>物理记录</th><th>ERC</th><th>本轮判定</th></tr>''']
    for r in items:
        values=[r['ip'].upper(),r['electrical'],r['waveforms']['status'],r['physical']['status'],r['physical'].get('erc','—'),r['gate']]
        page.append('<tr>'+''.join(f'<td class="{x}">{x}</td>' for x in values)+'</tr>')
    page.append('</table></article>')
    for r in items:
        name=r['ip'];s=spec(name)
        page.append(f'<article><h2>{name.upper()} · <code>{str(r["revision"])[:8]}</code></h2>')
        page.append(f'规格 {s["version"]} · 仿真条件 {r.get("cases","—")} · 测量记录 {r.get("records","—")} · 日志告警行 {r.get("warnings","—")}')
        page.append('<table><tr><th>指标</th><th>下限</th><th>最小</th><th>最大</th><th>上限</th><th>样本数</th></tr>')
        for metric,record in r.get('extrema',{}).items():
            lo,hi=s['limits'][metric]
            fmt=lambda x: '—' if x is None else f'{x:.6g}'
            page.append('<tr><td>'+metric+'</td>'+''.join('<td>'+fmt(x)+'</td>' for x in (lo,record['min'],record['max'],hi,record['samples']))+'</tr>')
        page.append('</table><details><summary>证据与状态</summary><pre>'+html.escape(json.dumps(r,indent=2))+'</pre></details></article>')
    return '\n'.join(page+['</html>'])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--gate',action='store_true')
    parser.add_argument('--ip',choices=(*IPS,'all'),default='all')
    args=parser.parse_args()
    items=[collect(ip) for ip in IPS if args.ip in ('all',ip)]
    dest=ROOT/'runs';dest.mkdir(exist_ok=True)
    dump(dest/'dashboard.json',items)
    (dest/'dashboard.html').write_text(render(items))
    for item in items: print(item['ip'],item['electrical'],item['waveforms']['status'],item['physical']['status'],'=>',item['gate'])
    print(dest/'dashboard.html')
    if args.gate and any(i['gate']!='PASS' for i in items): raise SystemExit(1)
