"""loop_depths() as it was up to v1.6.0 (all pairs). Reference for sim/order_equiv_test.py."""
import pyclipper
from edgeburn.model import point_in_poly, Polyline
from edgeburn.kerf import _bbox


def loop_depths(loops: list[Polyline]) -> list[int]:
    """For each closed loop, how many of the other loops surround it."""
    boxes = [_bbox(pl) for pl in loops]
    areas = [abs(pyclipper.Area([(int(x * 1000), int(y * 1000)) for x, y in pl])) for pl in loops]
    depth = []
    for i, pl in enumerate(loops):
        bi = boxes[i]
        probe = pl[0]
        d = 0
        for j, other in enumerate(loops):
            if i == j or areas[j] <= areas[i]:
                continue
            bj = boxes[j]
            if bj[0] <= bi[0] and bj[1] <= bi[1] and bj[2] >= bi[2] and bj[3] >= bi[3] and point_in_poly(probe, other):
                d += 1
        depth.append(d)
    return depth


