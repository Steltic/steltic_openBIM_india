"""Vector projections and section cuts of placed IFC bodies in project mm."""

from collections import defaultdict
from dataclasses import dataclass

import ifcopenshell
import numpy as np
from shapely import Polygon, union_all

from .member_clashes import read_members


def unit(vector):
    vector = np.asarray(vector, dtype=float)
    return vector / np.linalg.norm(vector)


def view_axes(normal, up=(0, 0, 1)):
    normal = unit(normal)
    if abs(np.dot(normal, up)) > 0.98:
        up = (0, 1, 0)
    right = unit(np.cross(up, normal))
    return np.array([right, np.cross(normal, right), normal])


ISO = view_axes((1.1, -1.4, 0.86))
PLAN = np.eye(3)


@dataclass
class Surface:
    rings: list
    tone: str
    light: float
    depth: float


def polygon_rings(poly):
    return [np.asarray(r.coords)[:, :2] for r in (poly.exterior, *poly.interiors)]


class Scene:
    def __init__(self, path, ids):
        model = ifcopenshell.open(str(path))
        products = [p for p in model.by_type("IfcElement") if p.Tag in ids and p.Representation]
        members = read_members(model, products)
        self.bodies = {m.product.Tag: m.solid.transform(m.matrix[:3, :]) for m in members}
        missing = ids - self.bodies.keys()
        if missing:
            raise ValueError(f"IFC has no physical body for {sorted(missing)[:8]}")

    def selected(self, ids, tone, center=None, radius=None):
        result = {}
        for key in ids:
            if key not in self.bodies:
                continue
            solid = self.bodies[key]
            if center is not None:
                # Only receiver display lengths are clipped; actual IFC end cuts and
                # drillings on the selected steel still come through the kernel.
                for i in range(3):
                    normal = np.eye(3)[i]
                    solid = solid.trim_by_plane(normal, center[i] - radius)
                    solid = solid.trim_by_plane(-normal, -center[i] - radius)
            if not solid.is_empty():
                result[key] = solid, tone
        return result


def surfaces(items, axes, origin, detail=False):
    """Project the front faces in depth order. Merge coplanar triangles to preserve holes."""
    transform = np.column_stack((axes, -axes @ origin))
    collection = []
    for solid, tone in items.values():
        shown = solid.transform(transform)
        if not detail:
            contours = shown.project().to_polygons()
            if contours:
                collection.append(
                    Surface(contours, tone, 1.0, (shown.bounding_box()[2] + shown.bounding_box()[5]) / 2)
                )
            continue
        mesh = shown.to_mesh64()
        vertices = np.asarray(mesh.vert_properties)[:, :3]
        triangles = vertices[np.asarray(mesh.tri_verts)]
        normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        areas = np.linalg.norm(normals, axis=1)
        visible = normals[:, 2] > np.maximum(1e-8, 1e-6 * areas)
        faces = defaultdict(list)
        for tri, norm, area in zip(triangles[visible], normals[visible], areas[visible]):
            normal = norm / area
            key = (*np.round(normal, 6), round(float(normal @ tri[0]), 4))
            faces[key].append(tri)
        for key, tris in faces.items():
            polygon = union_all([Polygon(t[:, :2]) for t in tris], grid_size=0.0001)
            if polygon.is_empty:
                continue
            lighting = 0.88 + 0.13 * float(np.dot(key[:3], unit((-0.45, 0.65, 0.85))))
            depth = float(np.mean([tri[:, 2].mean() for tri in tris]))
            for piece in getattr(polygon, "geoms", [polygon]):
                if piece.geom_type == "Polygon" and piece.area > 0.001:
                    collection.append(Surface(polygon_rings(piece), tone, lighting, depth))
    return sorted(collection, key=lambda surface: surface.depth)


def section(items, axes, origin):
    transform = np.column_stack((axes, -axes @ origin))
    result = []
    for key, (solid, tone) in items.items():
        cut = solid.transform(transform).slice(0)
        contours = cut.to_polygons()
        if contours and cut.area() > 0.0001:
            result.append((key, float(cut.area()), Surface(contours, tone, 0.86, 0.0)))
    return result
