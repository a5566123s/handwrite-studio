import merge as M
import numpy as np
from shapely import Point, LineString
from scipy.optimize import linear_sum_assignment
def edge(a,b):
 return Point(a) if np.array_equal(a,b) else LineString([a,b])

def evaluate(seq,P,G,F,E,mode):
 strokes=[];errors=[];Dists=[];joins=[];order=[]
 scale=np.diff(np.array(F.bounds).reshape(2,2),axis=0)[0]
 ids=[abs(k) for s in seq for k in s]
 assert sorted(ids)==sorted(P)
 if len(seq)!=len(E):errors.append('笔数%d/%d'%(len(seq),len(E)))
 for j,units in enumerate(seq):
  parts=[[]];progress=[];adjusted={k:x.copy().astype(float) for k,x in P.items()};source=[]
  for t,u in enumerate(units):
   k=abs(u);path=P[k][::1 if u>0 else -1]
   if t:
    a=abs(units[t-1]);x=parts[-1][-1];y=path[0]
    label=f'{a}>{k}';pair=G[a].union(G[k])
    dist=float(np.linalg.norm((x-y)/scale)/2**.5)
    ok=pair.covers(edge(x,y)) and any(z.covers(Point(x)) and z.covers(Point(y)) for z in M.polygons(pair)) and dist<=M.LIMIT
    action=mode.get(label,'merge')
    join=dict(pair=label,op=action,endpointDistance=dist,direct=bool(ok))
    if action=='lift':parts.append([]);ok=True
    elif action=='reroute':
     assert not ok
     shared=G[a].intersection(G[k])
     if not shared.is_empty and dist<=M.LIMIT:
      q=np.array(shared.representative_point().coords[0])
      # Replace the two terminal points only. Check both new legs in their own ink.
      if G[a].covers(edge(parts[-1][-2],q)) and G[k].covers(edge(q,path[1])):
       adjusted[a][-1]=q;adjusted[k][0]=q;parts[-1][-1]=q;path=path.astype(float).copy();path[0]=q
       join['shared']=q.tolist();ok=True
      elif G[a].covers(edge(x,q)) and G[k].covers(edge(q,y)):
       parts[-1].append(q);join['shared']=q.tolist();ok=True
    if not ok:errors.append(label+('间距' if dist>.11 else '墨检'))
    joins.append(join)
   parts[-1].extend(path)
   cost,span=M.segment_costs([M.sample(P[k],F.bounds)],[E[j]])
   v=float(cost[0,0,int(u<0)]);interval=span[0,0,int(u<0)]
   progress.append(float(interval.mean()))
   source.append(dict(reverseDistance=float(cost[0,0,1]),expandedIndex=k,reversed=u<0,distance=v,interval=interval.tolist()))
   if v>M.LIMIT:errors.append('U%d %.2f%%'%(k,v*100))
  for row in source:
   k=row['expandedIndex']
   if not np.array_equal(adjusted[k],P[k]):
    cost,span=M.segment_costs([M.sample(adjusted[k],F.bounds)],[E[j]])
    row['adjustedDistance']=float(cost[0,0,0])
    if cost[0,0,0]>M.LIMIT:errors.append(f'U{k}改道超限')
    progress[source.index(row)]=float(span[0,0,0].mean())
  if any(b<=a for a,b in zip(progress,progress[1:])):errors.append('S%d进度'%(j+1))
  # Sample by cumulative drawn length only; lifts have zero length.
  paths=[np.array(x) for x in parts]
  lens=[np.r_[0,np.cumsum(np.linalg.norm(np.diff(x/scale,axis=0),axis=1))] for x in paths]
  lengths=np.cumsum([0]+[x[-1] for x in lens])
  samples=[]
  for z in np.linspace(0,lengths[-1],64):
   h=np.searchsorted(lengths[1:],z,side='left')
   samples.append([np.interp(z-lengths[h],lens[h],axis) for axis in paths[h].T])
  samples=(np.array(samples)-np.array(F.bounds[:2]))/scale
  ds=np.linalg.norm(samples-E,axis=2).mean(axis=1)/2**.5
  Dists.append(ds)
  strokes.append(dict(sourceUnits=source,parts=[x.tolist() for x in paths],wholeDistance=float(ds[j])))
 if len(seq)==len(E):
  order=(linear_sum_assignment(Dists)[1]+1).tolist()
  if order!=list(range(1,len(E)+1)):errors.append('整笔分配冲突')
 for s,n in zip(strokes,order):s['referenceStroke']=n
 return dict(strokes=strokes,joins=joins,errors=errors,referenceOrder=order)
