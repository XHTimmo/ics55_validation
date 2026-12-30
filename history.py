"""Regression of known-bad development evidence using local raw samples only."""
import csv
from measurements import edges, read, require, score, time_axis
from validate import ROOT, dump, spec


def prior_bgr():
    # The previous run's raw directory was reused. Keep this a report-only
    # regression and identify it separately from waveform measurements.
    with (ROOT.parent/'ics55_ecos_bgr/reports/history/rev1_mc.csv').open() as f:
        row,=[r for r in csv.DictReader(f) if r['seed']=='31']
    tc=(float(row['vmax'])-float(row['vmin']))*1e6/165/1.2
    result=score(spec('bgr'),{'tc_ppm_C':tc})
    require(result['status']=='FAIL','prior BGR excursion missed')
    return dict(source='reported extrema, rounded',seed=31,**result)


def prior_pvd():
    folder=ROOT.parent/'ics55_ecos_pvd/build/chain_v0'
    found=[]
    traces=list(folder.glob('*/data'))
    require(len(traces)==18,'expected 18 historical chains in '+str(folder))
    for path in sorted(traces):
        name=path.parent.name
        rows=time_axis(read(path,6),7930,2)
        transitions=edges(rows,float(name.split('_')[-3]))
        offset=150
        s=spec('pvd')
        for i,(up,down) in enumerate(zip(s['up_V'],s['down_V'])):
            end=offset+60+2*round((up-down+.24)*1000)
            sequence=''.join(edge[0] for edge in transitions if offset+15<=edge[1]<end+14)
            if sequence!='+-': found.append(dict(case=name,pls=i,edges=sequence))
            offset=end+40
    require([(r['case'].split('_')[0],r['pls']) for r in found]==[('cbest',5),('cbest',6),('rcworst',5)],'old PVD failures changed')
    return found


if __name__=='__main__':
    result={'bgr':prior_bgr(),'pvd':prior_pvd()}
    (ROOT/'runs').mkdir(exist_ok=True)
    dump(ROOT/'runs/history.json',result)
    print(result)
