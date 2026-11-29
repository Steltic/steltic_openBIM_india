
"""Verify the issued analytical view against the native frame or CFS portal calculation."""
import csv
from collections import defaultdict
import json
import math
import re

from scene import digest


def verify_analysis(page, job):
    contents = page.read_text(encoding="utf8")
    portal = re.search(r'<script\b[^>]*\bid="portal-actions"[^>]*>(.*?)</script>', contents, re.S)
    if portal:
        package = json.loads((job/"design/calc_package_cfs.json").read_bytes())
        results = package["portal"]["results_by_combo"]
        expected = {name:{label:[row.get(k) for k in ("P_N","V_N","M_Nmm")]
                          for label,row in combo["forces"].items()} for name,combo in results.items()}
        if not expected or json.loads(portal[1]) != expected:
            raise ValueError(f"{page.name}: saved portal force combinations differ from the native calculation")
        return {"combinations":len(expected)}

    match = re.search(r"\bconst DATA\s*=\s*", contents)
    if not match:
        raise ValueError(f"{page.name}: missing analytical frame data")
    data, _ = json.JSONDecoder().raw_decode(contents[match.end():])
    sources = {"geometry_viewer":job/"viewer_3d.html"}
    for name in ("model_opensees.py","design/member_schedule.csv","design/calc_package.json","design/cfg_snapshot.json","load_plan.json"):
        if (job/name).is_file():
            sources[name] = job/name
    if data["meta"].get("source_sha256") != {key:digest(path) for key,path in sources.items()}:
        raise ValueError(f"{page.name}: rebuild the analytical view from the issued native files")

    with (job/"design/member_schedule.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = {int(row["ele_tag"]):row for row in csv.DictReader(stream) if row.get("ele_tag")}
    elements = {int(item["tag"]):item for item in data["elements"]}
    if len(elements) != len(data["elements"]) or not rows or rows.keys() - elements.keys():
        raise ValueError(f"{page.name}: incomplete analytical member inventory")
    # Some legacy native schedules use newtons and millimetres.
    fields = {"Pc":(("P_comp_kN",1),("P_comp_N",.001)), "Pt":(("P_tens_kN",1),("P_tens_N",.001)),
              "Mx":(("M_major_kNm",1),("Mz_kNm",1),("Mx_kNm",1),("Mz_Nmm",1e-6),("Mx_Nmm",1e-6)),
              "My":(("M_minor_kNm",1),("My_kNm",1),("My_Nmm",1e-6)), "V":(("V_kN",1),("V_N",.001))}
    package = json.loads((job/"design/calc_package.json").read_bytes())
    by_section = defaultdict(list)
    if re.search(r"\bIS\s*800\b", str(package.get("code","")), re.I):
        for group in package["members"]:
            inputs = group.get("inputs") or {}
            result = group.get("strength_worst") or {}
            if inputs.get("role") and inputs.get("section") and isinstance(result.get("dc"),(float,int)) and result["dc"] >= 0:
                key = (inputs["role"],inputs["section"])
                by_section[key].append((group.get("id") or "-".join(key),result))
    represented = {}
    for tag, row in rows.items():
        element = elements[tag]
        if (element["sec"] != row["section"] or element.get("role") != (row.get("role") or None) or
                element["combo"] != (row.get("governing_combo") or None)):
            raise ValueError(f"{page.name}: analytical section or combination differs on element {tag}")
        choices = by_section[(row.get("role"),row["section"])]
        group_id, result = choices[0] if len(choices)==1 else (None,{})
        if element.get("util_group") != group_id or element.get("util") != result.get("dc"):
            raise ValueError(f"{page.name}: strength decision differs on element {tag}")
        if group_id:
            represented[group_id] = result
        for field, alternatives in fields.items():
            expected = next((float(row[col])*factor for col,factor in alternatives if row.get(col)), None)
            actual = element["f"].get(field)
            if not (actual == expected or actual is not None and expected is not None and
                    math.isclose(actual,expected,rel_tol=1e-9,abs_tol=1e-8)):
                raise ValueError(f"{page.name}: {field} differs from the native schedule on element {tag}")
    if data["strength_groups"].keys() != represented.keys():
        raise ValueError(f"{page.name}: missing or unexpected native strength group")
    for key, native in represented.items():
        group = data["strength_groups"][key]
        if group["dc"] != native["dc"] or group["combination"] != native.get("combination"):
            raise ValueError(f"{page.name}: native strength group {key} differs from the frame calculation")
    return {"elements":len(elements),"scheduled_members":len(rows),"strength_groups":len(data["strength_groups"])}
