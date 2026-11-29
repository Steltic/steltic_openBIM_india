"""Independently read the published glTF accessors, coordinates and source binding."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct
import uuid

import numpy as np
import ifcopenshell
import ifcopenshell.geom
from steltic_openbim_india.geometry import frame, member_body_ends
from scene import geometry_key, issued_ifc, read_handoff


def surface_signature(points, indices):
    """Identify the oriented material triangles independently of face and vertex numbering."""
    faces = np.asarray(indices).reshape(-1, 3)
    vertices, mapping = np.unique(np.rint(np.asarray(points, dtype="<f4").astype(float) * 1e6).astype("<i8"),
                                  axis=0, return_inverse=True)
    numbered = mapping[faces]
    first = numbered.argmin(axis=1)
    oriented = np.take_along_axis(numbered, (first[:, None] + np.arange(3)) % 3, axis=1)
    ordered = oriented[np.lexsort(oriented.T[::-1])].astype("<i8")
    digest = hashlib.sha256(vertices.tobytes())
    digest.update(ordered.tobytes())
    return digest.digest()


def issued_surfaces(root, case, source):
    settings = ifcopenshell.geom.settings()
    settings.set("mesher-linear-deflection", 0.001)
    settings.set("context-identifiers", ["Body"])
    shapes = {}
    products = {}
    with issued_ifc(root, case) as model:
        for row in (*source["members"], *source["panels"]):
            name = "steltic:india:" + source["project"]["id"] + ":product:" + row["id"]
            guid = ifcopenshell.guid.compress(uuid.uuid5(uuid.NAMESPACE_URL, name).hex)
            product = model.by_guid(guid)
            assert product.Name == row["id"]
            key = geometry_key(product)
            if key not in shapes:
                shape = ifcopenshell.geom.create_shape(settings, product)
                points = np.asarray(shape.geometry.verts).reshape(-1, 3)
                shapes[key] = surface_signature(points, shape.geometry.faces)
            products[row["id"]] = (guid, shapes[key])
    return products


def verify(root, out, cases=None):
    counts = Counter()
    if cases is None:
        cases = json.loads((root / "acceptance.json").read_bytes())["cases"]
    for case in cases:
        source = read_handoff(root, case)
        expected_surfaces = issued_surfaces(root, case, source)
        for unit in case["native"]:
            data = (out / f"{case['id']}-{unit}.glb").read_bytes()
            magic, version, length, jlen, jtype = struct.unpack_from("<4sIII4s", data)
            assert (magic, version, length, jtype) == (b"glTF", 2, len(data), b"JSON")
            doc = json.loads(data[20 : 20 + jlen])
            blen, kind = struct.unpack_from("<I4s", data, 20 + jlen)
            assert kind == b"BIN\0" and len(data) == 28 + jlen + blen
            assert doc["extras"]["ifc_sha256"] == case["sha256"]["model.ifc"]
            assert (doc["extras"]["case"], doc["extras"]["unit"]) == (case["id"], unit)
            views = doc["bufferViews"]
            access = doc["accessors"]
            meshes = []
            signatures = []
            for mesh in doc["meshes"]:
                (prim,) = mesh["primitives"]
                pos = access[prim["attributes"]["POSITION"]]
                face = access[prim["indices"]]
                pv = views[pos["bufferView"]]
                fv = views[face["bufferView"]]
                start = 28 + jlen
                points = np.frombuffer(
                    data, offset=start + pv["byteOffset"], dtype="<f4", count=pos["count"] * 3
                ).reshape(-1, 3)
                idx = np.frombuffer(
                    data,
                    offset=start + fv["byteOffset"],
                    dtype={5123: "<u2", 5125: "<u4"}[face["componentType"]],
                    count=face["count"],
                )
                assert np.isfinite(points).all() and idx.size % 3 == 0 and idx.max() < len(points)
                np.testing.assert_array_equal(points.min(axis=0), pos["min"])
                np.testing.assert_array_equal(points.max(axis=0), pos["max"])
                meshes.append(points * 1000.0)
                signatures.append(surface_signature(points, idx))
            rows = {
                r["id"]: r
                for k in ("members", "panels")
                for r in source[k]
                if r.get("unit", "Main") == unit
            }
            linked = {check for row in rows.values() for check in row.get("checks", [])}
            expected_checks = {check["id"]:check for check in source["checks"] if check["id"] in linked}
            assert doc["extras"]["checks"] == expected_checks, (case["id"], unit, "viewer calculation records")
            products = [doc["nodes"][i] for i in doc["nodes"][0]["children"]]
            assert len(products) == len(rows) and set(rows) == {o["name"] for o in products}
            assert len({o["extras"]["guid"] for o in products}) == len(rows)
            for o in products:
                row = rows[o["name"]]
                m = np.array(o["matrix"]).reshape(4, 4).T
                pos = m[:3, 3] * 1000
                obj = o["extras"]
                points = meshes[o["mesh"]]
                assert (obj["role"], obj["material"]) == (row["role"], row["material"])
                assert obj["checks"] == row.get("checks", []), (case["id"], row["id"], "viewer check links")
                assert (obj["guid"], signatures[o["mesh"]]) == expected_surfaces[row["id"]], (
                    case["id"], row["id"], "viewer surface differs from the saved IFC Body"
                )
                if "profile" in row:
                    a, b = member_body_ends(row)
                    x, y, z = frame(row["start"], row["end"], row.get("ref_direction"))
                    np.testing.assert_allclose(m[:3, :3], np.array([x, y, z]).T, rtol=0, atol=1e-7)
                    np.testing.assert_allclose(pos, a, rtol=0, atol=0.02)
                    # Detailed end cuts can remove the complete nominal end face. Such
                    # objects must remain inside their nominal cutback/sweep extent.
                    low, high = points[:, 2].min(), points[:, 2].max()
                    length = np.linalg.norm(np.subtract(b, a))
                    assert low >= -0.08 and high <= length + 0.08, (
                        case["id"],
                        row["id"],
                        low,
                        high,
                        length,
                    )
                    assert obj["profile"] == row["profile"] and obj.get("end_profile") == row.get(
                        "end_profile"
                    )
                    assert (
                        abs(obj["length_mm"] - np.linalg.norm(np.subtract(row["end"], row["start"])))
                        <= 0.001
                    )
                    counts["members"] += 1
                else:
                    placed = points @ m[:3, :3].T + pos
                    outline = np.array(row["outline"])
                    end = outline + m[:3, 2] * row["thickness_mm"]
                    expected = np.vstack((outline, end))
                    np.testing.assert_allclose(
                        [placed.min(axis=0), placed.max(axis=0)],
                        [expected.min(axis=0), expected.max(axis=0)],
                        rtol=0,
                        atol=0.08,
                        err_msg=case["id"] + "/" + row["id"],
                    )
                    assert obj["openings"] == len(row.get("openings", []))
                    counts["panels"] += 1
            assert doc["extras"]["members"] + doc["extras"]["panels"] == len(rows)
            counts["units"] += 1
        print(case["id"], "verified", flush=True)
    print(dict(counts))
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validation", required=True, type=Path)
    parser.add_argument("--scenes", required=True, type=Path)
    a = parser.parse_args()
    verify(a.validation, a.scenes)
