"""Reconstruct rectangular PDF tables from observed rules and positioned words."""
from collections import defaultdict


TOL = 1.6


def _axes(values):
    clusters = []
    for value in sorted(values):
        if not clusters or value-clusters[-1][-1] > TOL:
            clusters.append([value])
        else:
            clusters[-1].append(value)
    return [sum(g)/len(g) for g in clusters]


def _covered(segments, axis, lo, hi):
    end = lo
    for y, a, b in sorted(segments, key=lambda row:row[1]):
        if abs(y-axis)>TOL or b<end-TOL or a>end+TOL:
            continue
        end = max(end,b)
        if end >= hi-TOL:
            return True
    return False


def _grid(hs, vs, words, page_no):
    xs, ys = _axes(v[0] for v in vs), _axes(h[0] for h in hs)
    rows, cols = len(ys)-1, len(xs)-1
    if rows<2 or cols<2 or rows*cols>5000:
        return None
    if not all(_covered(hs, y, xs[0], xs[-1]) for y in (ys[0],ys[-1])):
        return None
    if not all(_covered(vs, x, ys[0], ys[-1]) for x in (xs[0],xs[-1])):
        return None
    grid = [[None]*cols for _ in range(rows)]
    unseen = {(r,c) for r in range(rows) for c in range(cols)}
    cells = []
    for r in range(rows):
        for c in range(cols):
            if (r,c) not in unseen:
                continue
            region, pending = set(), [(r,c)]
            unseen.remove((r,c))
            while pending:
                a,b=pending.pop()
                region.add((a,b))
                for dr,dc,horiz,edge in [(-1,0,True,ys[a]),(1,0,True,ys[a+1]),
                                         (0,-1,False,xs[b]),(0,1,False,xs[b+1])]:
                    nxt=(a+dr,b+dc)
                    if nxt not in unseen:
                        continue
                    wall = _covered(hs, edge, xs[b],xs[b+1]) if horiz else _covered(vs,edge,ys[a],ys[a+1])
                    if not wall:
                        unseen.remove(nxt)
                        pending.append(nxt)
            r1,c1=min(a for a,b in region),min(b for a,b in region)
            r2,c2=max(a for a,b in region)+1,max(b for a,b in region)+1
            if len(region)!=(r2-r1)*(c2-c1):
                return None
            x0,y0,x1,y1=xs[c1],ys[r1],xs[c2],ys[r2]
            located=[w for w in words if x0 <= (w[0]+w[2])/2 < x1 and y0 <= (w[1]+w[3])/2 < y1]
            bands=[]
            for w in sorted(located,key=lambda w:(w[1],w[0])):
                if not bands or w[1]-bands[-1][0][1]>max(2,(w[3]-w[1])*.35):
                    bands.append([])
                bands[-1].append(w)
            text="\n".join(" ".join(w[4] for w in sorted(band,key=lambda w:w[0])) for band in bands)
            grid[r1][c1]=text
            cells.append({"row":r1+1,"col":c1+1,"rowspan":r2-r1,"colspan":c2-c1,"text":text,
                          "bbox":[round(x,2) for x in (x0,y0,x1,y1)]})
    if not any(c["text"] for c in cells):
        return None
    return {"page":page_no,"bbox":[round(x,2) for x in (xs[0],ys[0],xs[-1],ys[-1])],
            "method":"intersecting_vector_rules","rows":grid,"cells":cells}


def ruled_tables(page, page_no):
    horizontal, vertical = [], []
    def add(x0,y0,x1,y1):
        if abs(y0-y1)<.6 and abs(x0-x1)>4:
            horizontal.append(((y0+y1)/2,min(x0,x1),max(x0,x1)))
        elif abs(x0-x1)<.6 and abs(y0-y1)>4:
            vertical.append(((x0+x1)/2,min(y0,y1),max(y0,y1)))
    for obj in page.get_drawings():
        for item in obj["items"]:
            if item[0]=="l":
                add(*item[1],*item[2])
            elif item[0]=="re":
                x0,y0,x1,y1=item[1]
                if obj.get("type")=="f" and (x1-x0)<=2:
                    add((x0+x1)/2,y0,(x0+x1)/2,y1)
                elif obj.get("type")=="f" and (y1-y0)<=2:
                    add(x0,(y0+y1)/2,x1,(y0+y1)/2)
                elif obj.get("type")!="f":
                    add(x0,y0,x1,y0)
                    add(x0,y1,x1,y1)
                    add(x0,y0,x0,y1)
                    add(x1,y0,x1,y1)
    if len(horizontal)*len(vertical)>500_000:
        return []
    links=defaultdict(set)
    for h,(y,left,right) in enumerate(horizontal):
        for v,(x,top,bot) in enumerate(vertical):
            if left-TOL<=x<=right+TOL and top-TOL<=y<=bot+TOL:
                links[h].add(~v)
                links[~v].add(h)
    words=page.get_text("words")
    unseen=set(links)
    tables=[]
    while unseen:
        component=set()
        stack=[unseen.pop()]
        while stack:
            pos=stack.pop()
            component.add(pos)
            extra=links[pos] & unseen
            unseen-=extra
            stack.extend(extra)
        table=_grid([horizontal[i] for i in component if i>=0],[vertical[~i] for i in component if i<0],words,page_no)
        if table:
            tables.append(table)
    return sorted(tables,key=lambda t:(t["bbox"][1],t["bbox"][0]))
