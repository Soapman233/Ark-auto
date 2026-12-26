"""Independent visual checks for one M01 opening in the introductory lesson.

Read only. The caller must separately establish the training HUD, round 1,
expanded shop, guiding text, capacity, bonds and a sequence of fresh frames.
No result in this module grants permission to move or proves an input.
"""
from hashlib import sha256

from desktop_tutorial_board import VIEW, direction
from desktop_lesson_board import _right_arrow


SOURCE = 9
TILE = (10, 4)
CARD = "chess_char_1_14_a"
BEFORE, AFTER = "deploy_prompt", "deployed_bonds"


def _badge(rgb, x, y):
    """One pale, vertical I on a dark level badge. No text substitutions."""
    import numpy as np
    patch = rgb[y-10:y+11,x-10:x+11]
    if patch.shape != (21,21,3):
        return False
    gray = patch.min(axis=2)
    if max(gray[:, :6].max(), gray[:, 15:].max()) >= 115:
        return False
    mask = gray > 120
    ys, xs = np.nonzero(mask)
    if not 24 <= len(xs) <= 60 or not (2 <= ys.min() <= 5 and 15 <= ys.max() <= 18):
        return False
    widths = mask[5:16].sum(axis=1)
    return bool(2 <= np.ptp(xs)+1 <= 4 and widths.min() >= 2 and widths.max() <= 4)


def _highlight(image):
    """All four white edges of the first bond's lesson highlight."""
    import numpy as np
    bright = image[50:145,545:650].min(axis=2) > 235
    h = bright.sum(axis=1)
    v = bright.sum(axis=0)
    return all(np.count_nonzero(line >= minimum) >= 2 for line,minimum in
               ((h[:6],70),(h[-7:],70),(v[9:16],70),(v[92:100],70)))


def _geometry(reader):
    """Use the measured camera ratio once, before any candidate scores exist."""
    import numpy as np

    m = reader.model
    if (len(reader.centers)!=10 or tuple(reader.centers[SOURCE])!=(923,482)
            or len(reader.cells)!=19 or reader.cells.get(TILE)!=(532,292)
            or not .8 <= reader.threshold <= 1 or m.vocab[0]!="<empty>"
            or "拜松" not in m.vocab or list(m.dirs)!=["RIGHT","LEFT","UP","DOWN"]
            or reader.centers!=m.hand_views.get(VIEW)
            or set(reader.cells)!={tuple(t) for t in m.stages["m01"]["tiles"]}):
        return None
    views=[]
    for name in ("normal", VIEW):
        h=m.H.get(name)
        if h is None or h.shape!=(3,3) or not np.isfinite(h).all():
            return None
        det=abs(float(np.linalg.det(h)))
        if not np.isfinite(det) or det<=0:
            return None
        views.append((det,h[2]))
    scales={}
    for tile, point in reader.cells.items():
        # _scale is a horizontal magnification factor, normal / expanded.
        # A source-pixel crop needs the opposite ratio, and the two axes of
        # this perspective projection have different pitches. Preserve aspect
        # ratio with the square root of the local projected area ratio.
        # For H[col,row,1] -> [u/w,v/w] the area Jacobian is |det H| / |w|^3.
        areas=[]
        for det,denominator in views:
            w=abs(float(denominator @ [tile[1],tile[0],1.]))
            if not 1e-6<=w<=1e6:
                return None
            areas.append(det/w**3)
        scale=(areas[1]/areas[0])**.5
        anchor = m._anchor("m01",tile,VIEW)
        if not .75 <= scale <= .90 or max(abs(a-b) for a,b in zip(point,anchor))>1:
            return None
        scales[tile] = scale
    return scales


def _label(m, probabilities):
    p = probabilities[1:]
    idx = int(p.argmax())
    total = float(p.sum())
    return dict(top=m.vocab[1+idx], score=round(float(p[idx])/total,4) if total>0 else 0.,
                empty=round(float(probabilities[0]),4))


def _scores(reader, rgb, lit, before, scales):
    import numpy as np
    m = reader.model
    # The orange source disc sits exactly on the calibrated bench center.
    # Use that center for every slot, without the ordinary bench's +4 bias.
    crops = [m._crop(lit,x,y) for x,y in reader.centers]
    crops.extend(m._crop(lit,*xy,scales[t]) for t,xy in reader.cells.items())
    # Keep the regular prediction, including its ordinary geometry and lighting.
    # Never select a crop by score. A strong disagreement vetoes the result.
    if before:
        x,y = reader.centers[SOURCE]
        crops.append(m._crop(rgb,x,y+4))
    else:
        x,y = reader.cells[TILE]
        original_scale = m._scale(TILE,VIEW)
        crops.extend(m._crop(arr,x,y,original_scale) for arr in (rgb,lit))
    pc,pd,pt = m._logits(crops)
    if any(arr.shape!=(len(crops),width) or not np.isfinite(arr).all()
           or arr.min()<0 or arr.max()>1 or not np.allclose(arr.sum(axis=1),1,atol=1e-5)
           for arr,width in ((pc,len(m.vocab)),(pd,4),(pt,12))):
        return None
    active = SOURCE if before else 10+list(reader.cells).index(TILE)
    raw = _label(m,pc[29])
    normalized = raw if before else _label(m,pc[30])
    target = pc[active]
    threshold = reader.threshold
    name = m.vocab.index("拜松")
    others = np.delete(pc[:29,0], active)
    if (float(others.min())<threshold or 1-float(target[0])<threshold
            or target[name]<threshold or pt[active,0]<threshold
            or normalized["top"]!="拜松" or raw["empty"]>1-threshold
            or raw["top"]!="拜松" and raw["score"]>=threshold):
        return None
    if not before and (float(pd[[active,29,30],0].min())<threshold
                       or float(pt[[29,30],0].min())<threshold):
        return None
    return dict(raw=raw, corrected=normalized, score=round(float(target[name]),5),
                tierScore=round(float(pt[active,0]),5), otherEmptyMin=round(float(others.min()),5),
                targetEmpty=round(float(target[0]),5), handChecked=10, boardChecked=19,
                facing=None if before else "RIGHT",
                facingScore=None if before else round(float(pd[[active,29,30],0].min()),5))


def inspect(reader, image, phase, *, allow_marker=False):
    """Read one unmodified 1280x720 BGR image with a desktop_tutorial_board.Reader.

    With allow_marker=True the arrow's idle animation may return a hand-only
    observation. Its tile is None, so it cannot confirm a deploy destination.
    """
    import numpy as np
    if (phase not in (BEFORE,AFTER) or not isinstance(image,np.ndarray)
            or image.shape!=(720,1280,3) or image.dtype!=np.uint8):
        return None
    before = phase==BEFORE
    white = float(np.percentile(image[368:406,1093:1278],99.9))
    if before and not 230<=white<=255 or not before and not 85<=white<=115:
        return None
    scales = _geometry(reader)
    if not scales:
        return None
    rgb = image[:,:,::-1]
    if before:
        if not _badge(rgb,893,397):
            return None
        clue = direction(image,reader.centers,reader.cells)
        if clue.get("sourceSlot")!=SOURCE:
            return None
        tile = clue.get("candidate")
        if tile!=TILE and not (allow_marker is True and tile is None):
            return None
        gain, lit = 1., rgb
    else:
        tile = TILE
        if not _highlight(image) or not _right_arrow(image,reader.cells[tile]):
            return None
        # Same white-HUD estimate as desktop_lesson_board. A LUT avoids
        # allocating a framebuffer-sized float array for a single read.
        gain = 255/white
        lut = np.minimum(np.arange(256,dtype=np.float32)*gain,255).astype(np.uint8)
        lit = lut[rgb]
        if not _badge(lit,504,212):
            return None
    evidence = _scores(reader,rgb,lit,before,scales)
    if not evidence:
        return None
    return dict(frame=sha256(np.ascontiguousarray(image)).hexdigest(),phase=phase,
                sourceSlot=SOURCE,tile=tile,id=CARD,gain=round(gain,4),
                cropScale=round(scales[TILE],6) if not before else 1.,**evidence)
