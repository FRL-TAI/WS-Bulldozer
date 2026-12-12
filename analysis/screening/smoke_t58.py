import sys,glob,json,pandas as pd,numpy as np
sys.path.insert(0,'analysis/validation')
from check_physics import settled_cut_rows
d=sys.argv[1]
for l in open(d+'/episodes.jsonl'):
    r=json.loads(l); print(r['episode_name'],r['status'])
for f in sorted(glob.glob(d+'/ep*_base.csv')):
    df=pd.read_csv(f); r=settled_cut_rows(df,allow_nonpositive=True)
    dev=r.depth-r.target_depth
    run=df[df.phase=='running']; fw=run[run.cmd_vx>0.05]
    stall=(fw.v_forward<0.2*fw.cmd_vx).mean()
    t0=run.t.iloc[0]; reach=run[(run.depth-run.target_depth).abs()<0.01].t
    print(f.split('/')[-1],'tgt',r.target_depth.iloc[0],'dev95 %.3f med %.3f'%(np.percentile(dev,95),dev.median()),'stall %.3f'%stall,'rows',len(r),'reach %.2f'%((reach.iloc[0]-t0) if len(reach) else -1),'dist %.2f'%run.distance.iloc[-1],'-Fx max %.0f'%(-run.F_total_x).max())
    print('  depth/1m:',' '.join('%.3f'%g.depth.mean() for _,g in r.groupby((r.distance//1).astype(int))))
    print('  -Fx kN/1m:',' '.join('%.1f'%(-g.F_total_x.mean()/1e3) for _,g in r.groupby((r.distance//1).astype(int))))
