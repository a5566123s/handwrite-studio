import math
from shapely import Point
from shapely.geometry import shape
from measure import curve,ink,alpha,np,union_all,LineString,sample,linear_sum_assignment
from precise import covered,rings
def feasible(u,ids,full=None):
    g=list(rings(u,ids if full is None else u))
    pts={s*i:curve(u[i])[::s] for i in ids for s in (1,-1)}
    adj={i:[j for j in pts if abs(i)!=abs(j) and covered(p[-1],pts[j][0],g)] for i,p in pts.items()}
    def walk(chain):
        if len(chain)==len(ids):
            yield chain
        else:
            for j in adj[chain[-1]]:
                if j not in chain and -j not in chain:
                    yield from walk(chain+[j])
    for i in pts:
        yield from walk([i])
def check(a,b,g):
    return g.covers(Point(a) if np.array_equal(a,b) else LineString([a,b]))
def part(u,g):
    geom=ink([r for i in g for r in u[abs(i)]['outline']])
    segs=[];pts=[];bridges=[]
    for j,i in enumerate(g):
        v=u[abs(i)]
        step=1 if i>0 else -1
        p=curve(v)[::step].tolist()
        if j:
            a,b=pts[-1],p[0]
            ok=covered(a,b,list(rings(u,g))) and check(a,b,geom)
            bridges.append(dict(units=[abs(g[j-1]),abs(i)],points=[a,b],inside=ok))
            if a!=b:segs.append(dict(command='L',points=[a,b],bridge=True))
        pts.extend(p if not pts or pts[-1]!=p[0] else p[1:])
        for s in v['designSkeleton'][::step]:
            segs.append(dict(unit=abs(i),command=s['command'],points=s['points'][::step]))
    assert all(a['points'][-1]==b['points'][0] for a,b in zip(segs,segs[1:]))
    # GEOS can leave a microscopic crack in a flat union. A second
    # association of the same primitives must still pass exact checks.
    method='flat'
    if any(not b['inside'] for b in bridges):
        alt=union_all([ink(u[abs(i)]['outline']) for i in g])
        if all(covered(*b['points'],list(rings(u,g))) and check(*b['points'],alt) for b in bridges):
            geom=alt
            method='by unit'
            for b in bridges:b['inside']=True
    return dict(unionMethod=method,chain=g,sourceUnits=list(map(abs,g)),outline=geom.__geo_interface__,skeleton=segs,polyline=pts,bridges=bridges)

def samples(parts,bounds):
    lo,hi=np.array(bounds).reshape(2,2)
    lines=[LineString((np.array(p['polyline'])-lo)/(hi-lo)) for p in parts]
    ends=np.cumsum([l.length for l in lines])
    out=[]
    for t in np.linspace(0,ends[-1],64):
        k=np.searchsorted(ends,t)
        out.append(lines[k].interpolate(max(0,t-(ends[k-1] if k else 0))).coords[0])
    return out

def verify(c,o,source):
    u,full,ref,paths,meta=source(c)
    groups=o['strokes']
    errors=[]
    if len(groups)!=len(paths):errors.append('逻辑笔数不符')
    ids=sorted(abs(i) for s in groups for g in s for i in g)
    if ids!=sorted(u): raise ValueError((c,ids,sorted(u)))
    strokes=[];proof=[]
    for n,gs in enumerate(groups,1):
        ps=[part(u,g) for g in gs]
        lifts=[dict(after=a['chain'][-1],before=b['chain'][0],up=a['polyline'][-1],down=b['polyline'][0]) for a,b in zip(ps,ps[1:])]
        if lifts:
            candidates=list(feasible(u,[abs(i) for g in gs for i in g]))
            prefix=o.get('requiredStart',{}).get(str(n),[])
            assert [i for g in gs for i in g][:len(prefix)]==prefix
            valid=[z for z in candidates if z[:len(prefix)]==prefix]
            proof.append(dict(stroke=n,geometric=candidates,admissible=len(valid)))
            if valid:errors.append(f'第{n}笔存在单链')
        strokes.append(dict(referenceStroke=n,parts=ps,partCount=len(ps),lifts=lifts))
    flat=[p for s in strokes for p in s['parts']]
    bridges=[b for p in flat for b in p['bridges']]
    for b in bridges:
        if not b['inside']:errors.append(str(b['units'])+'出墨')
    x=np.array([samples(s['parts'],full.bounds) for s in strokes])
    y=np.array([sample(p,ref.bounds) for p in paths])
    costs=np.linalg.norm(x[:,None]-y[None],axis=-1).mean(axis=-1)/math.sqrt(2)
    order=(linear_sum_assignment(costs)[1]+1).tolist()
    if order!=list(range(1,len(paths)+1)):errors.append('参考笔序不符')
    xor=full.symmetric_difference(ink([r for i in ids for r in u[i]['outline']])).area
    a,b=alpha(full),alpha(union_all([shape(p['outline']) for p in flat]))
    t,v=a>=8,b>=8
    iou=float((t&v).sum()/(t|v).sum())
    cov=float((t&v).sum()/t.sum())
    if xor or iou!=1 or cov!=1 or not np.array_equal(a,b):errors.append('轮廓差异')
    audit=dict(chains=groups,expected=len(paths),order=order,distances=costs.tolist(),partCounts=list(map(len,groups)),
        lifts=[s['lifts'] for s in strokes],singleChainCheck=proof,bridges=bridges,iou=iou,coverage=cov,vectorXor=xor,alphaDiff=int((a!=b).sum()),errors=errors)
    return audit,dict(character=c,reference=meta,strokes=strokes)
