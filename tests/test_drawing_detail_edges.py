import pymupdf
import pytest
from reportlab.pdfgen.canvas import Canvas

from steltic_openbim_india.audit_details import check_detail
from steltic_openbim_india.audit_pdf import Strokes


@pytest.mark.parametrize(("preparation", "section"), [
    ({"leg_mm": 6, "second_leg_x_mm": -2, "second_leg_y_mm": 5}, [(0, 0), (6, 0), (-2, 5)]),
    ({"leg_mm": 6, "section_outline_mm": [[0, 0], [6, 0], [2, 4], [0, 5]]},
     [(0, 0), (6, 0), (2, 4), (0, 5)]),
    ({"weld_type": "cjp", "width_mm": 8, "throat_mm": 10,
      "section_outline_mm": [[-6, -5], [4, -5], [6, 5], [-4, 5]]},
     [(-6, -5), (4, -5), (6, 5), (-4, 5)]),
])
def test_saved_detail_requires_every_prepared_weld_edge(tmp_path, preparation, section):
    part = dict(id="W", kind="weld", start=[0, 0, 0], end=[0, 0, 20], **preparation)
    joint = dict(id="J", parts=[part], members=[])
    views = [dict(axes=list(axes), origin_pt=[50 + i*95, 50], points_per_mm=2.,
                  receiver_clip_pt=[0, 0, 300, 120])
             for i, axes in enumerate(((0, 1), (0, 2), (1, 2)))]
    detail = dict(part_ids=["W"], sheet="D", projections=views)
    # Two real PDF pages share the same physical weld. On page two the XY
    # outline lacks one unique bevel edge on both the start and end faces.
    path = tmp_path/"weld-edges.pdf"
    canvas = Canvas(str(path), pagesize=(300, 120))
    for omit in (False, True):
        for v in views:
            i, j = v["axes"]
            def paper(p):
                return v["origin_pt"][0]+2*p[i], v["origin_pt"][1]+2*p[j]
            start = [(x, y, 0) for x, y in section]
            end = [(x, y, 20) for x, y in section]
            for ring in (start, end):
                for k, p in enumerate(ring):
                    if omit and (i, j) == (0, 1) and k == 1:
                        continue
                    canvas.line(*paper(p), *paper(ring[(k+1) % len(ring)]))
            for a,b in zip(start,end):
                canvas.line(*paper(a), *paper(b))
        canvas.showPage()
    canvas.save()
    with pymupdf.open(path) as doc:
        for index, expected in enumerate(([], ["printed connection part or hole edge"]*2)):
            missing = []
            check_detail(joint, detail, Strokes(doc[index]),
                         lambda ok, check, subject: missing.append(check) if not ok else None, {})
            assert missing == expected
