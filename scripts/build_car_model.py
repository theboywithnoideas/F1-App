"""Builds the Race Mode F1 car (2022+ ground-effect shape) and exports src/static/f1car.glb.

Run:  blender -b -P scripts/build_car_model.py -- <out.glb> [preview.png]

Axes (Blender): +X forward, +Z up, +Y left. Units: metres. Front axle x=+1.95, rear axle x=-1.65
(matches the physics model). Separate nodes: Body, FrontWing, RearWing, Wheel_FL/FR/RL/RR so the
game can detach wings and spin wheels. Materials are named so the game can re-tint them:
Livery (team colour), Accent (dark team colour), Carbon, Tyre, Band (tyre compound), Rim, Helmet, Visor.
"""
import math
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT = argv[0] if argv else "f1car.glb"
PREVIEW = argv[1] if len(argv) > 1 else None

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
col = scene.collection


# ----------------------------------------------------------------------------- materials
def material(name, rgb, metal=0.0, rough=0.5):
    m = bpy.data.materials.new(name)
    try:
        m.use_nodes = True
    except Exception:
        pass
    b = m.node_tree.nodes.get("Principled BSDF") if m.node_tree else None
    if b:
        b.inputs["Base Color"].default_value = (*rgb, 1)
        b.inputs["Metallic"].default_value = metal
        b.inputs["Roughness"].default_value = rough
    m.diffuse_color = (*rgb, 1)
    m.metallic, m.roughness = metal, rough
    return m


M = {
    "Livery": material("Livery", (0.05, 0.2, 0.8), 0.25, 0.32),
    "Accent": material("Accent", (0.02, 0.05, 0.2), 0.2, 0.4),
    "Carbon": material("Carbon", (0.025, 0.025, 0.028), 0.1, 0.45),
    "Tyre": material("Tyre", (0.018, 0.018, 0.018), 0.0, 0.9),
    "Band": material("Band", (0.95, 0.8, 0.1), 0.0, 0.6),
    "Rim": material("Rim", (0.06, 0.06, 0.07), 0.6, 0.35),
    "Helmet": material("Helmet", (0.92, 0.92, 0.9), 0.1, 0.25),
    "Visor": material("Visor", (0.01, 0.01, 0.015), 0.5, 0.08),
}


class Builder:
    """Collects geometry into one bmesh per output object, with per-face material indices."""

    def __init__(self, name):
        self.name, self.bm, self.mats = name, bmesh.new(), []

    def mi(self, mat):
        if mat not in self.mats:
            self.mats.append(mat)
        return self.mats.index(mat)

    def face(self, verts, mat, smooth):
        f = self.bm.faces.new(verts)
        f.material_index, f.smooth = self.mi(mat), smooth
        return f

    def rings(self, rings, mat, smooth=True, cap0=True, cap1=True, closed=True):
        bm = self.bm
        vs = [[bm.verts.new(p) for p in r] for r in rings]
        n = len(rings[0])
        for a, b in zip(vs, vs[1:]):
            for i in range(n if closed else n - 1):
                j = (i + 1) % n
                self.face((a[i], a[j], b[j], b[i]), mat, smooth)
        if cap0:
            self.face(vs[0][::-1], mat, False)
        if cap1:
            self.face(vs[-1], mat, False)

    # superellipse cross-sections along X (chassis, sidepods, pods)
    def loft_x(self, sections, mat, n=20):
        rings = []
        for x, cy, cz, hw, hh, p in sections:
            r = []
            for i in range(n):
                t = 2 * math.pi * i / n
                c, s = math.cos(t), math.sin(t)
                r.append((x, cy + hw * math.copysign(abs(c) ** (2 / p), c), cz + hh * math.copysign(abs(s) ** (2 / p), s)))
            rings.append(r)
        self.rings(rings, mat)

    # a 2-D profile in the X-Z plane extruded across Y (wing elements, endplates, plates)
    def prism(self, prof, y0, y1, mat, smooth=False):
        self.rings([[(x, y0, z) for x, z in prof], [(x, y1, z) for x, z in prof]], mat, smooth=smooth)

    # tube along a polyline (halo, suspension, mirror stalks)
    def tube(self, pts, r, mat, n=10):
        pts = [Vector(p) for p in pts]
        rings, prev_u = [], None
        for i, p in enumerate(pts):
            t = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
            u = prev_u if prev_u is not None else (Vector((0, 0, 1)) if abs(t.z) < 0.9 else Vector((1, 0, 0)))
            u = (u - t * u.dot(t)).normalized()
            prev_u, v = u, t.cross(u)
            rings.append([tuple(p + (u * math.cos(2 * math.pi * k / n) + v * math.sin(2 * math.pi * k / n)) * r)
                          for k in range(n)])
        self.rings(rings, mat)

    def ellipsoid(self, c, r, mat, nu=20, nv=12):
        rings = []
        for j in range(1, nv):
            phi = math.pi * j / nv - math.pi / 2
            rings.append([(c[0] + r[0] * math.cos(phi) * math.cos(2 * math.pi * i / nu),
                           c[1] + r[1] * math.cos(phi) * math.sin(2 * math.pi * i / nu),
                           c[2] + r[2] * math.sin(phi)) for i in range(nu)])
        bm = self.bm
        vs = [[bm.verts.new(p) for p in ring] for ring in rings]
        for a, b in zip(vs, vs[1:]):
            for i in range(nu):
                j = (i + 1) % nu
                self.face((a[i], a[j], b[j], b[i]), mat, True)
        bot, top = bm.verts.new((c[0], c[1], c[2] - r[2])), bm.verts.new((c[0], c[1], c[2] + r[2]))
        first, last = vs[0], vs[-1]
        for i in range(nu):
            self.face((first[(i + 1) % nu], first[i], bot), mat, True)
            self.face((last[i], last[(i + 1) % nu], top), mat, True)

    def finish(self, origin=(0, 0, 0)):
        bm = self.bm
        bm.verts.ensure_lookup_table()
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bmesh.ops.translate(bm, verts=bm.verts, vec=-Vector(origin))
        me = bpy.data.meshes.new(self.name + "Mesh")
        bm.to_mesh(me)
        bm.free()
        for m in self.mats:
            me.materials.append(M[m])
        try:
            me.set_sharp_from_angle(angle=math.radians(50))
        except Exception:
            pass
        ob = bpy.data.objects.new(self.name, me)
        ob.location = origin
        col.objects.link(ob)
        return ob


def airfoil(x_le, z_le, chord, aoa_deg, thick=0.11, camber=0.05, n=10):
    """Inverted (downforce) airfoil in X-Z: leading edge at x_le, trailing edge rearwards and up by aoa."""
    a = math.radians(aoa_deg)
    up, lo = [], []
    for i in range(n + 1):
        u = (1 - math.cos(math.pi * i / n)) / 2           # cosine spacing 0..1 from LE to TE
        yt = 5 * thick * (0.2969 * math.sqrt(u) - 0.126 * u - 0.3516 * u ** 2 + 0.2843 * u ** 3 - 0.1036 * u ** 4)
        yc = -camber * 4 * u * (1 - u)                     # camber downwards (inverted wing)
        up.append((u, yc + yt))
        lo.append((u, yc - yt))
    pts = up + lo[::-1][1:-1]
    out = []
    for u, v in pts:
        x, z = -u * chord, v * chord
        out.append((x_le + x * math.cos(a) - z * math.sin(a), z_le - x * math.sin(a) + z * math.cos(a)))
    return out


def rounded(cx, cz, hx, hz, p=4.0, n=24):
    return [(cx + hx * math.copysign(abs(math.cos(t)) ** (2 / p), math.cos(t)),
             cz + hz * math.copysign(abs(math.sin(t)) ** (2 / p), math.sin(t)))
            for t in (2 * math.pi * i / n for i in range(n))]


# ----------------------------------------------------------------------------- body
body = Builder("Body")
# monocoque: nose → cockpit → engine cover → tail   (x, cy, cz, half-width, half-height, squareness)
body.loft_x([
    (3.18, 0, 0.150, 0.05, 0.035, 2.4),
    (2.95, 0, 0.175, 0.09, 0.055, 2.4),
    (2.55, 0, 0.225, 0.13, 0.085, 2.6),
    (2.00, 0, 0.300, 0.18, 0.125, 2.8),
    (1.45, 0, 0.380, 0.24, 0.180, 3.0),
    (0.95, 0, 0.430, 0.29, 0.215, 3.2),
    (0.55, 0, 0.440, 0.33, 0.215, 3.4),
    (0.10, 0, 0.455, 0.36, 0.240, 3.4),
    (-0.25, 0, 0.520, 0.30, 0.350, 2.6),
    (-0.75, 0, 0.480, 0.25, 0.300, 2.4),
    (-1.40, 0, 0.410, 0.17, 0.215, 2.4),
    (-2.00, 0, 0.360, 0.09, 0.130, 2.2),
    (-2.30, 0, 0.340, 0.04, 0.060, 2.0),
], "Livery", n=24)
# sidepods with the ground-effect undercut
for s in (1, -1):
    body.loft_x([
        (0.98, s * 0.47, 0.420, 0.08, 0.120, 3.5),
        (0.85, s * 0.56, 0.410, 0.19, 0.180, 3.5),
        (0.45, s * 0.60, 0.390, 0.23, 0.215, 3.2),
        (-0.20, s * 0.58, 0.365, 0.22, 0.215, 3.0),
        (-0.90, s * 0.46, 0.320, 0.17, 0.170, 2.6),
        (-1.50, s * 0.30, 0.280, 0.10, 0.110, 2.4),
        (-1.95, s * 0.18, 0.260, 0.04, 0.050, 2.2),
    ], "Livery", n=20)
    # inlet mouth
    body.loft_x([(0.995, s * 0.53, 0.43, 0.13, 0.09, 4), (0.985, s * 0.53, 0.43, 0.13, 0.09, 4)], "Carbon", n=16)
# engine cover spine / shark fin
body.prism([(-0.35, 0.80), (-1.95, 0.58), (-1.95, 0.42), (-0.35, 0.55)], -0.008, 0.008, "Accent")
# second-colour livery stripes: nose tip, sidepod flanks, engine-cover band
body.loft_x([(3.19, 0, 0.150, 0.052, 0.037, 2.4), (2.96, 0, 0.176, 0.092, 0.057, 2.4), (2.70, 0, 0.207, 0.118, 0.075, 2.5)],
            "Accent", n=24)
for s in (1, -1):
    body.loft_x([(0.70, s * 0.60, 0.330, 0.212, 0.095, 3.2), (0.10, s * 0.602, 0.315, 0.232, 0.10, 3.1),
                 (-0.60, s * 0.52, 0.290, 0.196, 0.085, 2.8), (-1.20, s * 0.38, 0.260, 0.13, 0.06, 2.5)], "Accent", n=20)
body.loft_x([(-0.45, 0, 0.535, 0.292, 0.335, 2.6), (-0.70, 0, 0.505, 0.262, 0.308, 2.4)], "Accent", n=24)
# floor (plan view polygon) + edge, diffuser, strakes
floor = [(1.55, 0.55), (1.30, 0.95), (-1.20, 0.95), (-1.30, 0.58), (-2.05, 0.52), (-2.05, -0.52), (-1.30, -0.58),
         (-1.20, -0.95), (1.30, -0.95), (1.55, -0.55)]
fb = body.bm
lo = [fb.verts.new((x, y, 0.040)) for x, y in floor]
hi = [fb.verts.new((x, y, 0.065)) for x, y in floor]
body.face(lo[::-1], "Carbon", False)
body.face(hi, "Carbon", False)
for i in range(len(floor)):
    j = (i + 1) % len(floor)
    body.face((lo[i], lo[j], hi[j], hi[i]), "Carbon", False)
body.prism([(-1.60, 0.06), (-2.30, 0.33), (-2.30, 0.35), (-1.60, 0.08)], -0.52, 0.52, "Carbon")
for y in (-0.5, -0.25, 0.25, 0.5):
    body.prism([(-1.6, 0.05), (-2.3, 0.05), (-2.3, 0.34), (-1.6, 0.07)], y - 0.006, y + 0.006, "Carbon")
# halo: central pillar + hoop
hoop = [(0.95, 0, 0.56), (0.92, 0, 0.74), (0.86, 0, 0.86)]
for k in range(0, 13):
    t = math.radians(k * 12)
    hoop.append((0.42 + 0.44 * math.cos(t), 0.27 * math.sin(t), 0.875 - 0.01 * k / 12))
for s in (1, -1):
    pts = [(x, s * y, z) for x, y, z in hoop[2:]] + [(0.30, s * 0.29, 0.80), (0.24, s * 0.30, 0.66)]
    body.tube(pts, 0.028, "Carbon", n=10)
body.tube(hoop[:3], 0.03, "Carbon", n=10)
# driver
body.ellipsoid((0.40, 0, 0.745), (0.15, 0.125, 0.13), "Helmet")
body.ellipsoid((0.475, 0, 0.765), (0.08, 0.11, 0.05), "Visor")
# roll hoop / airbox intake
body.loft_x([(0.06, 0, 0.90, 0.11, 0.07, 3), (0.04, 0, 0.90, 0.11, 0.07, 3)], "Carbon", n=16)
# mirrors
for s in (1, -1):
    body.tube([(0.80, s * 0.30, 0.58), (0.80, s * 0.44, 0.66)], 0.012, "Carbon", n=6)
    body.loft_x([(0.84, s * 0.47, 0.67, 0.08, 0.035, 3), (0.77, s * 0.47, 0.67, 0.08, 0.035, 3)], "Accent", n=12)
# suspension (front pushrod/wishbones, rear pullrod/wishbones) to the hubs
for s in (1, -1):
    for a, b in [((2.10, 0.14, 0.42), (1.95, 0.66, 0.42)), ((1.75, 0.20, 0.40), (1.95, 0.66, 0.42)),
                 ((2.15, 0.12, 0.26), (1.95, 0.66, 0.30)), ((1.70, 0.18, 0.26), (1.95, 0.66, 0.30)),
                 ((1.95, 0.66, 0.30), (1.90, 0.16, 0.55)),
                 ((-1.40, 0.20, 0.46), (-1.65, 0.58, 0.46)), ((-1.95, 0.12, 0.44), (-1.65, 0.58, 0.46)),
                 ((-1.40, 0.24, 0.24), (-1.65, 0.58, 0.28)), ((-1.95, 0.14, 0.24), (-1.65, 0.58, 0.28))]:
        body.tube([(a[0], s * a[1], a[2]), (b[0], s * b[1], b[2])], 0.016, "Carbon", n=6)
body_ob = body.finish()

# ----------------------------------------------------------------------------- front wing
fw = Builder("FrontWing")
span = 0.98
fw.prism(airfoil(3.42, 0.095, 0.44, 2, 0.10, 0.04), -span, span, "Carbon", smooth=True)
fw.prism(airfoil(3.00, 0.150, 0.24, 16, 0.10, 0.06), -span, span, "Livery", smooth=True)
fw.prism(airfoil(2.80, 0.215, 0.18, 30, 0.10, 0.06), -span, span, "Livery", smooth=True)
for s in (1, -1):
    fw.prism(rounded(3.05, 0.20, 0.36, 0.14, 5), s * (span - 0.004), s * (span + 0.012), "Accent")
    fw.prism(rounded(3.15, 0.09, 0.20, 0.04, 4), s * 0.22, s * 0.24, "Carbon")   # inner fence
fw_ob = fw.finish(origin=(3.05, 0, 0.15))

# ----------------------------------------------------------------------------- rear wing
rw = Builder("RearWing")
rw.prism(airfoil(-2.17, 0.80, 0.34, 10, 0.11, 0.06), -0.50, 0.50, "Accent", smooth=True)
rw.prism(airfoil(-2.46, 0.90, 0.20, 32, 0.10, 0.06), -0.50, 0.50, "Livery", smooth=True)   # DRS flap
rw.prism(airfoil(-2.20, 0.38, 0.16, 12, 0.10, 0.05), -0.42, 0.42, "Carbon", smooth=True)   # beam wing
for s in (1, -1):
    rw.prism(rounded(-2.40, 0.72, 0.26, 0.30, 4), s * 0.50, s * 0.515, "Livery")
rw.prism([(-2.02, 0.48), (-2.30, 0.84), (-2.36, 0.84), (-2.12, 0.48)], -0.012, 0.012, "Carbon")   # swan neck
rw_ob = rw.finish(origin=(-2.40, 0, 0.70))


# ----------------------------------------------------------------------------- wheels
def wheel(name, x, y, z, r_out, width):
    w = Builder(name)
    n_sec, n_rev = 18, 40
    r_in, hr = 0.229, (r_out - 0.229) / 2
    rc = 0.229 + hr
    sec = rounded(rc, 0.0, hr, width / 2, 3.2, n_sec)            # (radius, lateral)
    rings = []
    for k in range(n_rev):
        ph = 2 * math.pi * k / n_rev
        rings.append([(r * math.cos(ph), lat, r * math.sin(ph)) for r, lat in sec])
    rings.append(rings[0])
    # build as a torus: bridge ring k to k+1 (sections along the revolution)
    bm = w.bm
    vs = [[bm.verts.new(p) for p in r] for r in rings[:-1]]
    for k in range(n_rev):
        a, b = vs[k], vs[(k + 1) % n_rev]
        for i in range(n_sec):
            j = (i + 1) % n_sec
            w.face((a[i], b[i], b[j], a[j]), "Tyre", True)
    # compound band on both sidewalls + wheel cover discs
    for side in (1, -1):
        yy = side * (width / 2 + 0.004)
        for (ra, rb, mat, dy) in ((r_out - 0.075, r_out - 0.055, "Band", 0.0), (0.0, 0.232, "Rim", -side * 0.012)):
            inner = [bm.verts.new((ra * math.cos(2 * math.pi * k / n_rev), yy + dy, ra * math.sin(2 * math.pi * k / n_rev)))
                     for k in range(n_rev)] if ra > 0 else None
            outer = [bm.verts.new((rb * math.cos(2 * math.pi * k / n_rev), yy + dy, rb * math.sin(2 * math.pi * k / n_rev)))
                     for k in range(n_rev)]
            if inner:
                for k in range(n_rev):
                    q = (inner[k], inner[(k + 1) % n_rev], outer[(k + 1) % n_rev], outer[k])
                    w.face(q if side > 0 else q[::-1], mat, False)
            else:
                w.face(outer if side > 0 else outer[::-1], mat, False)
    bmesh.ops.translate(bm, verts=bm.verts, vec=Vector((x, y, z)))
    return w.finish(origin=(x, y, z))


wheels = [wheel("Wheel_FL", 1.95, 0.80, 0.36, 0.36, 0.305), wheel("Wheel_FR", 1.95, -0.80, 0.36, 0.36, 0.305),
          wheel("Wheel_RL", -1.65, 0.78, 0.36, 0.36, 0.405), wheel("Wheel_RR", -1.65, -0.78, 0.36, 0.36, 0.405)]

# ----------------------------------------------------------------------------- export
bpy.ops.export_scene.gltf(filepath=OUT, export_format="GLB", export_apply=True, export_yup=True,
                          export_materials="EXPORT", export_cameras=False, export_lights=False)
print("EXPORTED", OUT)

if PREVIEW:
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    col.objects.link(cam)
    cam.location = (5.2, 4.2, 2.3)
    d = Vector((0.2, 0, 0.35)) - cam.location
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    cam.data.lens = 40
    scene.camera = cam
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.rotation_euler = (0.6, 0.2, 0.8)
    col.objects.link(sun)
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.show_cavity = True
    scene.render.resolution_x, scene.render.resolution_y = 1200, 700
    scene.render.filepath = PREVIEW
    bpy.ops.render.render(write_still=True)
    print("PREVIEW", PREVIEW)
