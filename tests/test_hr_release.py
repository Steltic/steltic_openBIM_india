from pathlib import Path
import json
import math

import pytest


def test_slot_probes_cover_concave_vertices_and_islands_inside_the_cut():
    from shapely.geometry import Point, Polygon
    from steltic_openbim_india.audit_features import slot_probes
    cut=Polygon([(0,0),(10,0),(10,3),(3,3),(3,10),(0,10)],
                [[(.5,1),(.5,2),(1.5,2),(1.5,1)]])
    probes=[Point(p) for p in slot_probes(cut)]
    assert all(cut.contains(p) for p in probes)
    for ring in (cut.exterior,*cut.interiors):
        for vertex in ring.coords[:-1]:
            assert min(Point(vertex).distance(p) for p in probes)<.5
