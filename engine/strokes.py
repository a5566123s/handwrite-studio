"""Normalized stroke geometry. No browser/CSS rendering is required."""
from pathlib import Path
import math, re, xml.etree.ElementTree as ET
import numpy as np
from fontTools.pens.basePen import BasePen

from fontTools.svgLib.path import parse_path
from shapely import make_valid
from shapely.geometry import Polygon, GeometryCollection, LineString, Point
from shapely.ops import unary_union


ROOT=Path(__file__).resolve().parent
DATA=ROOT.parent/'assets'/'animcjk'
REV='99dba566b92daf45ae20d05e6c91d3f68d8619f2'
GEOMETRY_VERSION=3

class FlatPen(BasePen):
    def __init__(self, glyphset=None, tolerance=.25):
        super().__init__(glyphset);self.contours=[];self.current=[];self.tolerance=tolerance
    def _moveTo(self,p):
        if self.current:self.contours.append(self.current)
        self.current=[tuple(p)]
    def _lineTo(self,p): self.current.append(tuple(p))
    def _curveToOne(self,a,b,c):
        def recur(p,a,b,c,depth):
            chord=LineString([p,c]) if p!=c else Point(p)
            if depth>=14 or max(chord.distance(Point(a)),chord.distance(Point(b)))<=self.tolerance:
                self.current.append(tuple(c));return
            mid=lambda u,v:tuple((u[i]+v[i])/2 for i in (0,1))
            pa,ab,bc=mid(p,a),mid(a,b),mid(b,c);u,v=mid(pa,ab),mid(ab,bc);q=mid(u,v)
            recur(p,pa,u,q,depth+1);recur(q,v,bc,c,depth+1)
        recur(self.current[-1],tuple(a),tuple(b),tuple(c),0)
    def _qCurveToOne(self,a,b):
        p=self.current[-1]
        self._curveToOne(tuple(p[i]+2*(a[i]-p[i])/3 for i in (0,1)),tuple(b[i]+2*(a[i]-b[i])/3 for i in (0,1)),b)
    def _closePath(self):
        if self.current:
            if self.current[-1]!=self.current[0]:self.current.append(self.current[0])
            self.contours.append(self.current);self.current=[]
    def _endPath(self):
        if self.current:self.contours.append(self.current);self.current=[]
    def finish(self):self._endPath();return self.contours

def polygons(g):
    if isinstance(g,Polygon):return [g]
    if hasattr(g,'geoms'):return [p for child in g.geoms for p in polygons(child)]
    return []

def filled(contours):
    # Font/SVG nonzero winding: combine same-direction outlines; subtract holes
    # only from their containing outer rings, including nested islands.
    rings=[]
    for c in contours:
        if len(c)<3:continue
        p=Polygon(c)
        if p.area>.001:rings.append((p,1 if p.exterior.is_ccw else -1))
    rings.sort(key=lambda ps:-ps[0].area)
    result=GeometryCollection()
    for i,(p,sign) in enumerate(rings):
        containers=[(q,s) for q,s in rings[:i] if q.covers(p.representative_point())]
        winding=sum(s for _,s in containers)
        p=make_valid(p)
        if winding==0:result=result.union(p)
        elif winding+sign==0:result=result.difference(p)
        else:result=result.union(p)
    return make_valid(result)

def transform(value):
    m=np.eye(3)
    for name,args in re.findall(r'([A-Za-z]+)\s*\(([^)]*)\)',value or ''):
        a=[float(v) for v in re.findall(r'[-+]?(?:\d*\.)?\d+(?:[eE][-+]?\d+)?',args)]
        t=np.eye(3)
        if name=='matrix' and len(a)==6:t=np.array([[a[0],a[2],a[4]],[a[1],a[3],a[5]],[0,0,1.]])
        elif name=='translate':t[:2,2]=[a[0],a[1] if len(a)>1 else 0]
        elif name=='scale':t[0,0]=a[0];t[1,1]=a[1] if len(a)>1 else a[0]
        elif name=='rotate':
            angle=math.radians(a[0]);c,s=math.cos(angle),math.sin(angle);t[:2,:2]=[[c,-s],[s,c]]
            if len(a)==3:
                center=np.array(a[1:]);t[:2,2]=center-t[:2,:2]@center
        elif name in ('skewX','skewY'):t[0 if name=='skewX' else 1,1 if name=='skewX' else 0]=math.tan(math.radians(a[0]))
        else:raise ValueError('Unsupported SVG transform: '+name)
        m=m@t
    return m

def svg_contours(d,m):
    pen=FlatPen(tolerance=.35)
    parse_path(d,pen);result=[]
    for c in pen.finish():
        p=np.column_stack((np.array(c),np.ones(len(c))))@m.T;result.append(p[:,:2].tolist())
    return result

def load_svg(file):
    root=ET.parse(file).getroot();view=[float(x) for x in root.get('viewBox','0 0 1024 1024').split()]
    norm=np.array([[256/view[2],0,-view[0]*256/view[2]],[0,256/view[3],-view[1]*256/view[3]],[0,0,1.]])
    shapes={};clips={};animated=[]
    def walk(el,m):
        m=m@transform(el.get('transform'));tag=el.tag.split('}')[-1]
        if tag=='path':
            cs=svg_contours(el.get('d',''),m)
            if el.get('id'):shapes[el.get('id')]=filled(cs)
            if el.get('clip-path'):
                match=re.search(r'#([^\)]+)',el.get('clip-path'))
                if not match:raise ValueError('Invalid clip reference')
                if len(cs)!=1:raise ValueError('Animated stroke must have one continuous path')
                delay=re.search(r'--d:\s*([\d.]+)',el.get('style',''))
                animated.append((float(delay[1]) if delay else len(animated),match[1],LineString(cs[0])))
        elif tag=='clipPath':
            for use in el:
                href=use.get('href') or use.get('{http://www.w3.org/1999/xlink}href')
                if href:clips[el.get('id')]=href.lstrip('#')
        for child in el:walk(child,m)
    walk(root,norm)
    strokes=[]
    for _,cid,path in sorted(animated,key=lambda a:a[0]):
        shape=shapes[clips[cid]]
        if shape.is_empty or path.length<=0:raise ValueError('Empty stroke geometry')
        strokes.append({'shape':shape,'path':path})
    if not strokes:raise ValueError('No paired stroke geometry in '+str(file))
    return {'strokes':strokes,'shape':unary_union([s['shape'] for s in strokes]),'advance':256.,'source':str(file.relative_to(DATA)),'status':'standard'}
