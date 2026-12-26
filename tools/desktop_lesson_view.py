"""Classify M01 camera geometry during the first training deployment.

The caller must confirm the *same* lesson, round, carried operator and
active drag. The normal and drag cameras have almost identical ground
coordinates. A match here alone never proves an active gesture.
"""

# The two lower wooden crates are outside the first deployable tile.
# Coordinates are for BGR frames normalized by Maa to 1280 x 720.
_BOXES = {"shopExpanded": (572, 238, 137, 77), "drag": (601, 299, 167, 94)}
_RADIUS = 3


def _complete(frame):
    import numpy as np
    if not (type(frame) is np.ndarray and frame.shape == (720,1280,3) and frame.dtype == np.uint8):
        return False
    # Avoid matching a partially decoded frame containing only the landmark.
    return all(frame[y:y+45, x:x+55].std() > 5 for x,y in ((365,344),(833,196),(500,436)))


def _reference(before):
    """Accept an expanded reference only with a source disc and both rail patterns."""
    import numpy as np
    blue,green,red = before[469:495,910:936].astype("int16").transpose(2,0,1)
    disc = (red>215) & (green>95) & (green<205) & (blue<55) & (red-green>43)
    if not 410 <= disc.sum() <= 555 or not disc[9:17,9:17].all():
        return None
    x,y,w,h = _BOXES["shopExpanded"]
    pair = before[y:y+h,x:x+w].astype("float32")
    gray = pair.mean(2)
    # The same three metal bands occur on each crate. The dark bottom edge
    # spans both crates and is well below the brighter wooden faces.
    rails = np.abs(np.diff(gray[22:58],axis=1)).mean(0)
    if (pair[:,:,2].mean()-pair[:,:,0].mean() < 20
            or rails[[4,29,56,78,106,130]].min() < 14
            or any(gray[21:57,l:r].mean()-gray[60:67,l:r].mean() < 32
                   for l,r in ((4,57),(78,131)))):
        return None
    return gray


def _smooth(a):
    import numpy as np
    a = np.pad(a, ((1,1),(1,1)), mode="edge")
    a = (a[2:]+2*a[1:-1]+a[:-2])*.25
    return (a[:,2:]+2*a[:,1:-1]+a[:,:-2])*.25


def _correlation(image, template):
    """Small-shift normalized correlation without allocating a stack of crops."""
    import numpy as np
    win = np.lib.stride_tricks.sliding_window_view(image,template.shape)
    tpl = template - template.mean()
    variance = np.einsum("ijxy,ijxy->ij",win,win)-win.sum((2,3))**2/tpl.size
    scale = np.sqrt(np.maximum(1,variance)*(tpl*tpl).sum())
    return np.einsum("ijxy,xy->ij",win,tpl)/np.maximum(1,scale)


def _score(reference,held,name):
    import numpy as np
    from PIL import Image
    x,y,w,h = _BOXES[name]
    margin = _RADIUS
    area = held[y-margin:y+h+margin,x-margin:x+w+margin].astype("float32")
    if area[:,:,2].mean()-area[:,:,0].mean() < 5:
        return 0.
    seen = _smooth(area.mean(2))
    if name == "drag":
        reference = np.asarray(Image.fromarray(reference).resize((w,h),Image.Resampling.BILINEAR))
    tpl = _smooth(reference)
    # Both crates must agree on one offset. Do not search the whole board or
    # let a clear crate compensate for an obscured neighbour.
    left = _correlation(seen[:,:w//2+2*margin],tpl[:,:w//2])
    right = _correlation(seen[:,w//2:],tpl[:,w//2:])
    return float(np.minimum(left,right).max())


def camera(before,held):
    """Return the compatible coordinate system or None for ambiguous frames."""
    import numpy as np
    if not _complete(before) or not _complete(held):
        return None
    reference = _reference(before)
    if reference is None or np.shares_memory(before,held) or np.array_equal(before,held):
        return None
    expanded = _score(reference,held,"shopExpanded")
    drag = _score(reference,held,"drag")
    if expanded >= .92 and drag < .62:
        return "shopExpanded"
    if drag >= .84 and expanded < .62:
        return "drag"
    return None
