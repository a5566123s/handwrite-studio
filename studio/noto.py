"""Fit AnimCJK guides to Noto Sans CJK Regular in the Studio 200-unit frame."""
import math
from runtime import PROJECT as ROOT, native_modules
from glyph_sources import svg_record
import strokes
from functools import lru_cache
from types import FunctionType
import numpy as np
import shapely as sh
from shapely import affinity, LineString, MultiPoint, union_all
from shapely.geometry import mapping
from scipy.ndimage import gaussian_filter, gaussian_filter1d, distance_transform_edt, map_coordinates
from fontTools.ttLib import TTFont

@lru_cache
def face(region):
    path=ROOT / 'assets/fonts' / f'NotoSansCJK{region}-Regular.otf'
    f=TTFont(path)
    return f.getGlyphSet(), f.getBestCmap(), f['head'].unitsPerEm

def font_outline(v,c):
    gs, cmap, em=face("sc" if v=="-g" else "jp")
    pen=strokes.FlatPen(tolerance=0.35)
    gs[cmap[ord(c)]].draw(pen)
    outline=strokes.filled(pen.finish())
    return affinity.affine_transform(outline,[200/em,0,0,-200/em,0,176])

# Solve for a smooth deformation of the reference ink using coarse-to-fine image gradients.
N=128
S=112/200
grid=np.indices((N,N),dtype=float)
def raster(geom):
    sh.prepare(geom)
    return sh.contains_xy(geom,(grid[1]-8)/S,(grid[0]-8)/S)

def fit(source,target):
    a,b=raster(source),raster(target)
    flow=np.zeros_like(grid)
    for sigma,n in [(6,9),(3,10),(1.5,9),(.8,7)]:
        ref=gaussian_filter(a.astype(float),sigma)
        image=gaussian_filter(b.astype(float),sigma)
        ref/=max(ref.max(),1e-6)
        image/=max(image.max(),1e-6)
        dg=np.stack(np.gradient(ref))
        fields=[image,*np.gradient(image)]
        for _ in range(n):
            warped,gy,gx=[map_coordinates(z,grid+flow,order=1) for z in fields]
            grad=(dg+np.stack([gy,gx]))*.5
            diff=ref-warped
            step=grad*diff/((grad**2).sum(axis=0)+(diff/sigma)**2+.00001)
            flow+=gaussian_filter(step,(0,sigma*.8,sigma*.8))*1.5
            flow=gaussian_filter(flow,(0,.45,.45))
    distance=distance_transform_edt(b)-distance_transform_edt(~b)
    def transform(points):
        q=points+np.column_stack([map_coordinates(z,(points*S+8).T[::-1],order=1,mode="nearest") for z in flow[::-1]])/S
        # Refine across the stroke, leaving timing and longitudinal movement unchanged.
        for radius in [9,5]:
            tangent=np.gradient(q,axis=0)
            normal=tangent[:,::-1]*np.array([1,-1])/np.maximum(np.linalg.norm(tangent,axis=1)[:,None],1e-6)
            offsets=np.linspace(-radius,radius,17)
            probes=q[:,None]+normal[:,None]*offsets[:,None]
            values=map_coordinates(distance, np.moveaxis(probes*S+8,-1,0)[::-1],order=1,mode='nearest')/S
            best=np.argmax(values-.055*offsets**2,axis=1)
            shift=normal*offsets[best,None]
            q+=gaussian_filter1d(shift,1.45,axis=0,mode='nearest')
        return q
    return transform

def corrections(v,c):
    # Explicit local repairs, in 200-unit font coordinates. Preserve regional order.
    if c=='前' and v=='-g':
        return [[(50,11),(67,42)],[(149,10),(130,43)],[(12,46),(188,46)],
                [(30,73),(30,190)],[(30,78),(89,78),(89,179),(84,184),(62,184)],
                [(31,110),(88,110)],[(31,142),(88,142)],[(128,74),(128,154)],
                [(169,68),(169,177),(166,182),(160,184),(132,184)]]
    if c=='青':
        a=[(34,54),(166,54)]; b=[(100,9),(100,79)]
        return [[(25,27),(175,27)],*([a,b] if v=='-g' else [b,a]),[(13,79),(187,79)],
                [(47,98),(47,191)],[(47,103),(154,103),(154,178),(151,183),(146,185),(122,185)],
                [(48,128),(154,128)],[(48,154),(154,154)]]
    if c=='声' and v=='-g':
        return [[(15,32),(185,32)],[(100,9),(100,64)],[(27,64),(173,64)],
                [(40,93),(165,93),(165,147)],[(99,94),(99,136)],[(40,136),(165,136)],
                [(40,87),(40,121),(38,143),(33,158),(25,173),(11,188)]]

@lru_cache(maxsize=512)
def transfer(variant,char):
    if variant == "latin":
        from latin import PATHS, guides_for, letter_record
        target = font_outline(variant, char)
        if char in PATHS:
            return letter_record(char, target)
        lines = guides_for(char, target.bounds)
        return partition(char, target, lines, 0, 0, 0, False)
    record,src,_=svg_record(variant,char)
    target=font_outline(variant,char)
    sh.prepare(target)
    left,top,right,bottom=target.bounds
    x,y,x2,y2=src.bounds
    mult=np.array([(right-left)/(x2-x),(bottom-top)/(y2-y)])
    shift=np.array([left,top])-mult*np.array([x,y])
    aligned=affinity.affine_transform(src,[mult[0],0,0,mult[1],*shift])
    warp=fit(aligned,target)
    # Simultaneous AnimCJK a/b clips use the same clock. The first path is
    # the complete guide, later paths can contain reflected off-canvas leads.
    for stroke in record["strokes"]:
        stroke["parts"]=stroke["parts"][:1]
    parts=[p for stroke in record["strokes"] for p in stroke["parts"]]
    guides=corrections(variant,char)
    if guides: assert len(guides)==len(parts)
    lines=[]
    before=after=total=0
    for part in parts:
        base=LineString(np.array(part["polyline"])*mult+shift)
        d=np.linspace(0,base.length,max(4,math.ceil(base.length/1.7)+1))
        raw=sh.get_coordinates(sh.line_interpolate_point(base,d))
        moved=warp(raw)
        if guides:
            line=LineString(guides[len(lines)])
            moved=sh.get_coordinates(sh.line_interpolate_point(line,d/base.length,normalized=True))
        before+=int(sh.intersects_xy(target,*raw.T).sum())
        after+=int(sh.intersects_xy(target,*moved.T).sum())
        total+=len(raw)
        lines.append(LineString(moved).simplify(.23))
    return partition(char, target, lines, before, after, total, bool(guides))


def partition(char, target, lines, before, after, total, corrected):
    # Partition the actual target contours between ordered guides. Separate
    # cells share a narrow region at crossings, as pen strokes do.
    points=[]; owners=[]
    for i,line in enumerate(lines):
        d=np.linspace(0,line.length,max(2,math.ceil(line.length/2)+1))
        samples=sh.get_coordinates(sh.line_interpolate_point(line,d))
        points.extend(samples)
        owners.extend([i]*len(samples))
    if char.isascii():
        points = np.round(points, 5) + np.random.default_rng(0).uniform(-1e-5, 1e-5, (len(points), 2))
    pts,index=np.unique(points,axis=0,return_index=True)
    labels=np.array(owners)[index]
    vor=sh.voronoi_polygons(MultiPoint(pts),extend_to=target.envelope,ordered=True)
    cells=sh.get_parts(vor)
    masks=[]
    for i,line in enumerate(lines):
        if len(lines) == 1:
            masks.append(target)
            break
        zone = union_all(cells[labels==i]) if char.isascii() else sh.coverage_union_all(cells[labels==i])
        if zone.is_empty:raise ValueError('empty cell')
        overlap=line.buffer(5.6,quad_segs=8)
        region=target.intersection(zone.union(overlap))
        region=union_all(strokes.polygons(region))
        if region.area==0:raise ValueError('empty region')
        masks.append(region)
    # A Voronoi sliver can fall on a separate stroke. Send disconnected
    # pieces back to the adjacent painted region which shares the longest edge.
    displaced=[]
    for i,m in enumerate(masks):
        pieces=strokes.polygons(m)
        if len(pieces)<2:continue
        main=min(pieces,key=lambda q:(q.distance(lines[i]),-q.area))
        keep=[]
        for piece in pieces:
            if piece is main or piece.intersects(lines[i]):keep.append(piece)
            else:displaced.append(piece)
        masks[i]=union_all(keep)
    for piece in displaced:
        best=max(range(len(lines)),key=lambda j:(masks[j].intersection(piece).length,-lines[j].distance(piece)))
        masks[best]=masks[best].union(piece)
    delta=target.symmetric_difference(union_all(masks)).area/target.area
    assert delta < 1e-8,delta
    rows=[]
    islands=0
    for j, mask in enumerate(masks):
        number = j + 1
        row=dict(referenceStroke=number,parts=[],lifts=[])
        islands+=sum(not piece.intersects(lines[j]) and piece.area>1e-6 for piece in strokes.polygons(mask))
        row['parts'].append(dict(sourceUnits=[j+1],outline=mapping(mask),polyline=list(lines[j].coords)))
        rows.append(row)
    return dict(strokes=rows,character=char,group='noto',fullOutline=None),target,dict(
        manual=int(corrected),n=len(lines),logical=len(rows),before=before,after=after,total=total,islands=islands,delta=delta)


@lru_cache(maxsize=512)
def final_path(variant, char, width, height):
    # Quantize only once at the final ASS size, including non-uniform scaling.
    full = transfer(variant, char)[1]
    geometry = affinity.affine_transform(full, [width / 200, 0, 0, height / 200, 0, -height])
    return native_modules()[0].render.vector(geometry)


# Caller holds GEOMETRY_LOCK and installs the sweep settings in the renderer.
@lru_cache(maxsize=384)
def prepare_noto(variant, char, sweep):
    from shapely.errors import GEOSException
    try:
        record, full, stats = transfer(variant, char)
        prepare = native_modules()[0].render.prepare_glyph
        bound = FunctionType(prepare.__code__, dict(prepare.__globals__, ink=lambda _: full))
        glyph = bound(record)
        if any(b.area <= a.area for a, b in zip(glyph.complete, glyph.complete[1:])):
            raise ValueError("笔画没有新增墨迹")
        return glyph, dict(stats, strokeCount=len(record["strokes"]))
    except (GEOSException, ArithmeticError, AssertionError, KeyError, IndexError, ValueError) as exc:
        raise ValueError(f"Noto 黑体「{char}」拟合失败，建议切换该样式的字形来源。{exc}") from exc
