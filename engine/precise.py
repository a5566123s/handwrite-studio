"""Exact segment inclusion for the probe's decimal KAGE polygons."""
from fractions import Fraction as F

def xy(p):
    x,y=p[:2]
    def scale(t):
        v=F(str(t))*10
        return v.numerator if v.denominator==1 else v
    return scale(x),scale(y)

def sub(a,b):
    return a[0]-b[0],a[1]-b[1]

def cross(a,b):
    return a[0]*b[1]-a[1]*b[0]

def rings(units,ids):
    for i in ids:
        for raw in units[abs(i)]['outline']:
            p=list(map(xy,raw))
            yield list(zip(p,p[1:]+p[:1]))

def contains(edges,x,y,d):
    winding=0
    for (a,b),(c,e) in edges:
        side=(c-a)*(y-b*d)-(e-b)*(x-a*d)
        if not side and min(a,c)*d<=x<=max(a,c)*d and min(b,e)*d<=y<=max(b,e)*d:
            return True
        winding+=int(b*d<=y<e*d and side>0)-int(e*d<=y<b*d and side<0)
    return winding!=0

def covered(start,end,polys):
    a,b=xy(start),xy(end)
    v=sub(b,a)
    ts={F(0),F(1)}
    for edges in polys:
        for p,q in edges:
            w=sub(q,p)
            r=sub(p,a)
            det=cross(v,w)
            if det:
                s=cross(r,v)
                t=cross(r,w)
                if min(0,det)<=s<=max(0,det) and min(0,det)<=t<=max(0,det):
                    ts.add(F(t,det))
            elif v!=(0,0) and not cross(r,v):
                k=0 if v[0] else 1
                for z in [p,q]:
                    t=F(z[k]-a[k],v[k])
                    if 0<t<1:ts.add(t)
    cuts=sorted(ts)
    for t in cuts+[(l+r)/2 for l,r in zip(cuts,cuts[1:])]:
        d,n=t.denominator,t.numerator
        if not any(contains(edges,a[0]*d+v[0]*n,a[1]*d+v[1]*n,d) for edges in polys):
            return False
    return True
