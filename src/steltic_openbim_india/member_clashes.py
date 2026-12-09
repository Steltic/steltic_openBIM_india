"""Positive-volume intersections between physical member occurrences in an IFC4 model."""
from dataclasses import dataclass
from functools import lru_cache

import ifcopenshell.geom
import ifcopenshell.util.placement as placement
import ifcopenshell.util.unit
import manifold3d as manifold
import numpy as np
from shapely import box, STRtree


# mm³. Face, edge and point contact have zero volume.
VOLUME_TOLERANCE_MM3 = 1.0
# mm. Mean thickness of the overlap, 2V/S (V its volume, S its surface area). A slab of
# thickness t over a wide face measures t, so float noise on a large bearing face, which
# can pass the volume tolerance, stays thinner than this. A real interpenetration of a
# fraction of a millimetre or more is far thicker.
THICKNESS_TOLERANCE_MM = 0.05
CRITERION = ("A pair holds when the overlap volume exceeds volume_tolerance_mm3 and its mean "
             "thickness 2V/S exceeds thickness_tolerance_mm.")


def mean_thickness(volume, area):
    return 2 * volume / area if area > 0 else 0.0


@dataclass
class Member:
    product: object
    solid: object
    key: int
    matrix: np.ndarray
    inverse: np.ndarray
    bounds: np.ndarray


def body_of(product):
    return next(rep for rep in product.Representation.Representations if rep.RepresentationIdentifier == "Body")


def closed_solid(verts, faces, label):
    faces = np.asarray(faces, dtype=np.uint64).reshape(-1, 3)
    mesh = manifold.Mesh64(verts, faces)
    mesh.merge()
    solid = manifold.Manifold(mesh)
    if solid.status() == manifold.Error.NotManifold:
        # The IFC kernel can duplicate a tapered sweep's cap triangles.
        _, unique = np.unique(np.sort(faces, axis=1), axis=0, return_index=True)
        if len(unique) < len(faces):
            mesh = manifold.Mesh64(verts, faces[np.sort(unique)])
            mesh.merge()
            solid = manifold.Manifold(mesh)
    if solid.status() != manifold.Error.NoError or not solid.volume() > 0:
        raise ValueError(f"{label}: invalid closed solid ({solid.status()})")
    return solid


def read_members(model, products=None):
    """Read placed bodies with the IFC kernel, including occurrence-specific openings."""
    settings = ifcopenshell.geom.settings()
    settings.set("weld-vertices", True)
    settings.set("context-identifiers", ["Body"])
    scale = ifcopenshell.util.unit.calculate_unit_scale(model) * 1000
    if products is None:
        products = [obj for cls in ("IfcBeam", "IfcColumn", "IfcMember") for obj in model.by_type(cls)]
    geometries = {}

    @lru_cache(maxsize=None)
    def transform(place):
        if place is None:
            return np.eye(4)
        return transform(place.PlacementRelTo) @ placement.get_axis2placement(place.RelativePlacement)

    result = []
    for product in products:
        matrix = transform(product.ObjectPlacement).copy()
        matrix[:3, 3] *= scale
        inverse = np.linalg.inv(matrix)
        body = body_of(product)
        holes = []
        for rel in product.HasOpenings:
            opening = rel.RelatedOpeningElement
            relative = np.linalg.solve(transform(product.ObjectPlacement), transform(opening.ObjectPlacement))
            holes.append((tuple(item.id() for item in body_of(opening).Items), tuple(relative.round(9).flat)))
        signature = (tuple(item.id() for item in body.Items), tuple(sorted(holes)))
        if signature not in geometries:
            shape = ifcopenshell.geom.create_shape(settings, product)
            verts = np.asarray(shape.geometry.verts).reshape(-1, 3) * 1000
            faces = np.asarray(shape.geometry.faces, dtype=np.uint64).reshape(-1, 3)
            solid = closed_solid(verts, faces, product.Tag)
            geometries[signature] = (len(geometries), solid, verts)
        key, solid, verts = geometries[signature]
        placed = verts @ matrix[:3, :3].T + matrix[:3, 3]
        bounds = np.r_[placed.min(axis=0), placed.max(axis=0)]
        result.append(Member(product, solid, key, matrix, inverse, bounds))
    transform.cache_clear()
    return result


def intersections(members):
    """Filter by 3D bounds, then intersect triangulated steel in a member-local frame."""
    if not members:
        return
    bounds = np.asarray([member.bounds for member in members])
    footprints = box(bounds[:, 0], bounds[:, 1], bounds[:, 3], bounds[:, 4])
    index = STRtree(footprints)
    volumes = {}
    for i, first in enumerate(members):
        candidates = index.query(footprints[i])
        candidates = candidates[candidates > i]
        extents = np.minimum(bounds[i, 3:], bounds[candidates, 3:]) - np.maximum(bounds[i, :3], bounds[candidates, :3])
        for j in sorted(candidates[np.all(extents > 1e-7, axis=1)]):
            second = members[j]
            relative = (first.inverse @ second.matrix)[:3]
            signature = (first.key, second.key, tuple(relative.round(8).flat))
            if signature not in volumes:
                intersection = first.solid ^ second.solid.transform(relative)
                volume = intersection.volume()
                if intersection.status() != manifold.Error.NoError or not np.isfinite(volume):
                    raise ValueError(f"{first.product.Tag}/{second.product.Tag}: invalid solid intersection")
                volumes[signature] = volume, mean_thickness(volume, intersection.surface_area())
            volume, thickness = volumes[signature]
            if volume > VOLUME_TOLERANCE_MM3 and thickness > THICKNESS_TOLERANCE_MM:
                yield i, j, volume, thickness


def measure_members(model, expected_ids, members=None):
    if members is None:
        members = read_members(model)
    ids = [r.product.Tag for r in members]
    if len(ids) != len(expected_ids) or set(ids) != set(expected_ids):
        raise ValueError("Member solid inventory differs from the handoff")
    pairs = []
    for i, j, volume, thickness in intersections(members):
        a, b = sorted((ids[i], ids[j]))
        pairs.append([a, b, round(volume, 3), round(thickness, 4)])
    pairs.sort()
    return {"status": "hold" if pairs else "clear", "members_checked": len(members),
            "volume_tolerance_mm3": VOLUME_TOLERANCE_MM3, "thickness_tolerance_mm": THICKNESS_TOLERANCE_MM,
            "criterion": CRITERION, "pair_count": len(pairs),
            "columns": ["first_member", "second_member", "overlap_mm3", "overlap_thickness_mm"], "pairs": pairs}
