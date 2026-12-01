"""Time maps on original slide ink. The completed crop always comes from the input."""
from functools import lru_cache
import json
import os
from pathlib import Path

import numpy as np
from scipy import ndimage


def runs(mask):
    edges = np.diff(np.r_[False, mask, False].astype(int))
    return list(zip(np.where(edges == 1)[0], np.where(edges == -1)[0]))


def medians(char, root):
    f = Path(root) / (char + ".json")
    if not f.is_file():
        return None
    return _read_medians(f, f.stat().st_mtime_ns)


@lru_cache(maxsize=1024)
def _read_medians(file, modified):
    return json.loads(file.read_text())["medians"]


def hanzi_units(content, ink):
    # Only register licensed strokes where the source glyph positions are unambiguous.
    if not content or not all("\u3400" <= c <= "\u9fff" for c in content):
        return []
    cols = runs(ink.any(axis=0))
    if not cols:
        return []
    left, right = cols[0][0], cols[-1][1]
    pitch = (right - left) / len(content)
    cuts = [left]
    for i in range(1, len(content)):
        approx = left + pitch * i
        gaps = [(a+b)//2 for (_,a),(b,_) in zip(cols, cols[1:]) if abs((a+b)/2-approx)<pitch*.2]
        if not gaps:
            return []
        cuts.append(min(gaps, key=lambda x: abs(x-approx)))
    cuts.append(right)
    result = []
    for char, a, b in zip(content,cuts,cuts[1:]):
        ys,xs = np.where(ink[:,a:b])
        if not len(ys):
            return []
        root = os.environ.get("HANZI_DATA_DIR",Path(__file__).with_name("hanzi_data"))
        paths = medians(char,str(root))
        if not paths:
            return []
        flat = np.vstack(paths).astype(float)
        lo,hi = flat.min(axis=0),flat.max(axis=0)
        xy = np.array([a+xs.min(),ys.min()])
        size = np.array([np.ptp(xs),np.ptp(ys)])
        strokes = []
        for p in paths:
            q = (np.asarray(p)-lo)/np.maximum(1,hi-lo)
            q[:,1] = 1-q[:,1]
            strokes.append(q*size+xy)
        result.append((ys,xs+a,strokes,"registered_hanzi_median",char))
    return result


def components(ink, tex):
    labels,count = ndimage.label(ink,np.ones((3,3),int))
    units = []
    height = ink.shape[0]
    for k, sl in enumerate(ndimage.find_objects(labels),1):
        yy,xx = np.nonzero(labels[sl] == k)
        y,x = yy+sl[0].start,xx+sl[1].start
        w,h = int(np.ptp(x))+1,int(np.ptp(y))+1
        sy,sx = sl[0].start,sl[1].start
        # Infer only the shape supported by both the transcription and the ink.
        integral = ("\\int" in tex or "\\iint" in tex) and h>=max(24,height*.43) and .13<=w/h<=.50
        if integral:
            top = x[y < sy+h*.14].mean()
            bottom = x[y > sy+h*.86].mean()
            integral = top-bottom > w*.40
        if integral:
            # Snapshot the ink centre row by row, respecting the direction of the hook.
            path = np.array([(x[y==row].mean(),row) for row in range(sy,sy+h) if np.any(y==row)])
            paths,source,token = [path],"registered_integral_path","∫"
        elif tex and w>=9 and h<=max(5,w*.12):
            paths,source,token = [np.array([[sx,sy+(h-1)/2],[sx+w-1,sy+(h-1)/2]])],"horizontal_rule_template","horizontal rule"
        else:
            paths,source,token = [],"component_reveal",""
        units.append((y,x,paths,source,token))
    units.sort(key=lambda u: (int(u[1].min()),int(u[0].min())))
    if r"\frac" in tex:
        units = fraction_order(units)
    return units


def fraction_order(units):
    """Group a printed numerator, denominator and dividing rule as a unit."""
    groups = {}
    claimed = set()
    for i,(y,x,_,source,_) in enumerate(units):
        if source!="horizontal_rule_template":
            continue
        above,below = [],[]
        left,right,mid = x.min(),x.max(),y.mean()
        for j,(yy,xx,_,kind,_) in enumerate(units):
            if j==i or j in claimed or kind!="component_reveal":
                continue
            if xx.min()<left-3 or xx.max()>right+3 or np.ptp(yy)<4:
                continue
            if 0 < mid-yy.max() < 14:
                above.append(j)
            if 0 < yy.min()-mid < 14:
                below.append(j)
        if above and below:
            indices=above+below+[i]
            claimed.update(indices)
            groups[min(indices)]=[units[k] for k in indices]
    return [u for i,unit in enumerate(units)
            for u in (groups.get(i,[]) if i in claimed else [unit])]


def registration():
    path=Path(__file__).with_name("sample_registration.json")
    return _read_registration(path,path.stat().st_mtime_ns) if path.is_file() else {}


@lru_cache(maxsize=1)
def _read_registration(path, modified):
    return json.loads(path.read_text())


def registered_units(page, element, ink):
    entries=registration().get(page.get("source_sha256"),{}).get(element["id"],[])
    if not entries:
        return hanzi_units(element.get("content","").strip(),ink)
    rx,ry=element["bbox"][:2]
    remaining=ink.copy()
    mapped=[]
    for char,(left,top,right,bottom) in entries:
        a,b,c,d=left-rx,top-ry,right-rx,bottom-ry
        if not (0<=a<c<=ink.shape[1] and 0<=b<d<=ink.shape[0]):
            continue
        part=hanzi_units(char,remaining[b:d,a:c])
        if part:
            yy,xx,paths,kind,token=part[0]
            mapped.append((yy+b,xx+a,[p+[a,b] for p in paths],kind,token))
            remaining[b:d,a:c]=False
    if not mapped:
        return hanzi_units(element.get("content","").strip(),ink)
    mapped.extend(components(remaining,""))
    return sorted(mapped,key=lambda u:int(u[1].min()))


def source_time_map(page, element, image):
    x0,y0,x1,y1 = map(int,element["bbox"])
    rgb = np.asarray(image)[y0:y1,x0:x1,:3]
    h,w = rgb.shape[:2]
    ink = rgb.min(axis=2)<167
    base = np.broadcast_to(np.linspace(.001,1,w,dtype=np.float32),(h,w)).copy()
    if not ink.any():
        return base,[]
    # Large or unfamiliar scans can include texture or photographs. Use the declared
    # pixel fallback until their objects have been reviewed and registered.
    if not page.get("sample_index"):
        return base,[{"source":"page_reveal","animation_level":"page_reveal","object_id":element["id"]}]
    units = registered_units(page,element,ink) or components(ink,element.get("source_tex") or "")
    weights = [max(2.,np.sqrt(len(u[0])))*(1.6 if u[2] else 1.) for u in units]
    total = sum(weights)
    if not total:
        return base,[]
    out = np.ones((h,w),np.float32)
    records = []
    at = 0.
    for j,((y,x,paths,kind,token),weight) in enumerate(zip(units,weights)):
        dt = weight/total
        oid = f"{element['id']}.{j+1}"
        if paths:
            # Nearest path position maps the original anti-aliased ink to a real
            # trajectory. Source pixels are untouched by the registration.
            from scipy.spatial import cKDTree
            samples,progress = [],[]
            lengths = [np.linalg.norm(np.diff(p,axis=0),axis=1) for p in paths]
            full = sum(float(ds.sum()) for ds in lengths) or 1.
            before = 0.
            for k,(p,ds) in enumerate(zip(paths,lengths)):
                cum = np.r_[0,np.cumsum(ds)]
                t = np.linspace(0,cum[-1],max(2,int(cum[-1])+1))
                samples.append(np.column_stack([np.interp(t,cum,p[:,d]) for d in (0,1)]))
                progress.append((before+t)/full)
                records.append({"id":f"{oid}.{k+1}","object_id":oid,"source":kind,"glyph":token,
                    "animation_level":"stroke_template","points":np.around(p+[x0,y0],2).tolist(),
                    "start_fraction":at+dt*before/full,"end_fraction":at+dt*(before+cum[-1])/full})
                before += cum[-1]
            _,i = cKDTree(np.vstack(samples)).query(np.column_stack([x,y]))
            rel = np.concatenate(progress)[i]
        else:
            rel = (x-x.min()+.3)/(np.ptp(x)+1.)
            records.append({"id":oid,"object_id":oid,"source":kind,"animation_level":"page_reveal",
                            "start_fraction":at,"end_fraction":at+dt})
        out[y,x] = np.clip(at+dt*rel,0,1)
        at += dt
    # Include antialiased edges in their nearest component, avoiding late halos.
    _,near = ndimage.distance_transform_edt(~ink,return_indices=True)
    return np.clip(out[near[0],near[1]],0,1),records
