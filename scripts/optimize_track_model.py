"""Turns a big circuit model into a web-sized GLB plus a surface map for Race Mode.

Run headless:
    blender -b --factory-startup -P scripts/optimize_track_model.py -- <in.glb> <out_dir> <name>

Writes <out_dir>/<name>.glb (Draco-compressed, clutter removed, heavy parts decimated) and
<out_dir>/<name>.surface.json: a 1 m grid of what's on the ground (tarmac / kerb / grass / gravel / wall)
and a 2 m grid of ground height, both zlib + base64. The game uses it to line the model up with the
GPS track, to know when you're in the gravel, and to put the walls where the real barriers are.

Material names are those of the Silverstone 2024 model by Dave Love (Sketchfab, CC BY 4.0).
"""
import array
import base64
import json
import math
import re
import sys
import time
import zlib

import bpy
import bmesh

args = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT_DIR, NAME = args[0], args[1], args[2]
T0 = time.time()


def log(*a):
    print(f"[{time.time() - T0:6.1f}s]", *a, flush=True)


DROP_OBJECTS = {"8_24"}                       # tractors, TV gear, gazebos, cameramen
DROP_MATS = {"marshall", "MB_Sprinter_2014", "flag1", "flag1b", "flag2", "flag3", "flag4", "flag5", "jersey",
             "objects1", "metals1", "cameraman", "TV_Stuff", "tractor", "Gazebo_Tent", "serraglio", "distanz"}
ROAD = {"asphalt", "asph_pitlane"}
KERB = {"Curb_new", "curb"}
GRAVEL = {"sand_new", "sand-bordini"}
GRASS = {"grass", "grass_NM", "top2", "top2_NM", "top2_refl"}
WALL = {"barriers1", "tyreswall", "walls2", "fences1"}
DECIMATE = {"Curb_new": 0.3, "barriers1": 0.35, "structures": 0.4, "misc": 0.4, "gstands1": 0.5,
            "tyreswall": 0.4, "box1_multimap": 0.6, "sand-bordini": 0.5, "groove": 0.5, "groove2": 0.5,
            "groove3": 0.5, "box1": 0.5}
CLS = {"road": 1, "kerb": 2, "grass": 3, "gravel": 4, "wall": 5}


def base(name):
    return re.sub(r"\.\d{3}$", "", name or "")


bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=SRC)
log("imported")

for o in list(bpy.data.objects):
    if o.name.split(".")[0] in DROP_OBJECTS:
        bpy.data.objects.remove(o, do_unlink=True)

# apply transforms, then one object per material
for o in [o for o in bpy.data.objects if o.type == "MESH"]:
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    if len(o.data.materials) > 1:
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.separate(type="MATERIAL")
        bpy.ops.object.mode_set(mode="OBJECT")
for o in [o for o in bpy.data.objects if o.type != "MESH"]:
    bpy.data.objects.remove(o, do_unlink=True)
log("separated", len(bpy.data.objects), "objects")

groups = {}
for o in list(bpy.data.objects):
    mats = [m for m in o.data.materials if m]
    mname = base(mats[0].name) if mats else ""
    if mname in DROP_MATS or not len(o.data.polygons):
        bpy.data.objects.remove(o, do_unlink=True)
        continue
    o.name = mname
    groups.setdefault(mname, []).append(o)

# ---------------------------------------------------------------- surface map (from full-res geometry)
xs, ys = [], []
for name in ROAD | KERB | GRAVEL:
    for o in groups.get(name, []):
        for v in o.data.vertices:
            xs.append(v.co.x); ys.append(v.co.y)
PAD = 120.0
X0, Y0 = math.floor(min(xs) - PAD), math.floor(min(ys) - PAD)
X1, Y1 = math.ceil(max(xs) + PAD), math.ceil(max(ys) + PAD)
C, HC = 1.0, 2.0
W, H = int((X1 - X0) / C), int((Y1 - Y0) / C)
HW, HH = int((X1 - X0) / HC), int((Y1 - Y0) / HC)
cls = bytearray(W * H)
hgt = array.array("f", [math.nan]) * (HW * HH)
log("grid", W, "x", H, "height", HW, "x", HH)


def tris(o):
    me = o.data
    me.calc_loop_triangles()
    vs = me.vertices
    for t in me.loop_triangles:
        a, b, c = (vs[i].co for i in t.vertices)
        yield (a.x, a.y, a.z), (b.x, b.y, b.z), (c.x, c.y, c.z)


def fill(tri, cell, w, h, setter):
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = tri
    det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
    if abs(det) < 1e-9:
        return
    i0 = max(0, int((min(ax, bx, cx) - X0) / cell)); i1 = min(w - 1, int((max(ax, bx, cx) - X0) / cell))
    j0 = max(0, int((min(ay, by, cy) - Y0) / cell)); j1 = min(h - 1, int((max(ay, by, cy) - Y0) / cell))
    for j in range(j0, j1 + 1):
        py = Y0 + (j + 0.5) * cell
        for i in range(i0, i1 + 1):
            px = X0 + (i + 0.5) * cell
            l1 = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / det
            l2 = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / det
            l3 = 1 - l1 - l2
            if l1 >= -1e-6 and l2 >= -1e-6 and l3 >= -1e-6:
                setter(j * w + i, l1 * az + l2 * bz + l3 * cz)


def paint(names, code, with_height=True):
    n = 0
    def set_c(k, z):
        cls[k] = code
    def set_h(k, z):
        hgt[k] = z
    for name in names:
        for o in groups.get(name, []):
            for t in tris(o):
                fill(t, C, W, H, set_c)
                if with_height:
                    fill(t, HC, HW, HH, set_h)
                n += 1
    log("painted", names, n, "tris")


def paint_walls(names):
    n = 0
    for name in names:
        for o in groups.get(name, []):
            for t in tris(o):
                (ax, ay, az), (bx, by, bz), (cx, cy, cz) = t
                ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
                nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
                nl = math.sqrt(nx * nx + ny * ny + nz * nz) or 1
                if abs(nz) / nl > 0.5:      # only upright faces are barriers (flat ones are tops/ground)
                    continue
                n += 1
                for (ax, ay, _), (bx, by, _) in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
                    L = math.hypot(bx - ax, by - ay)
                    for s in range(int(L / 0.4) + 1):
                        f = s * 0.4 / L if L else 0
                        i = int((ax + (bx - ax) * f - X0) / C); j = int((ay + (by - ay) * f - Y0) / C)
                        if 0 <= i < W and 0 <= j < H:
                            cls[j * W + i] = CLS["wall"]
    log("walls", n, "tris")


paint(GRASS, CLS["grass"])
paint(GRAVEL, CLS["gravel"])
paint(ROAD, CLS["road"])
paint(KERB, CLS["kerb"])
paint_walls(WALL)

# heights: fill holes from neighbours, store as 2 cm steps above the lowest point, row-delta encoded
known = [z for z in hgt if z == z]
zmin = min(known) - 1.0
for _ in range(6):   # grow known heights into unknown cells
    nxt = hgt[:]
    for j in range(HH):
        for i in range(HW):
            k = j * HW + i
            if hgt[k] == hgt[k]:
                continue
            acc, cnt = 0.0, 0
            for dj, di in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                jj, ii = j + dj, i + di
                if 0 <= jj < HH and 0 <= ii < HW:
                    z = hgt[jj * HW + ii]
                    if z == z:
                        acc += z; cnt += 1
            if cnt:
                nxt[k] = acc / cnt
    hgt = nxt
hq = array.array("H", [0]) * (HW * HH)
for k, z in enumerate(hgt):
    hq[k] = 0 if z != z else max(1, min(65535, int(round((z - zmin) / 0.02))))
for j in range(HH):   # row delta (wrap-around uint16) – terrain is smooth, so this compresses well
    row = j * HW
    prev = 0
    for i in range(HW):
        v = hq[row + i]
        hq[row + i] = (v - prev) & 0xFFFF
        prev = v
if sys.byteorder != "little":
    hq.byteswap()

surface = {
    "name": NAME, "x0": X0, "y0": Y0, "cell": C, "w": W, "h": H,
    "classes": CLS, "cls": base64.b64encode(zlib.compress(bytes(cls), 9)).decode(),
    "hcell": HC, "hw": HW, "hh": HH, "zmin": zmin, "zstep": 0.02,
    "hgt": base64.b64encode(zlib.compress(hq.tobytes(), 9)).decode(),
}
with open(f"{OUT_DIR}/{NAME}.surface.json", "w") as f:
    json.dump(surface, f, separators=(",", ":"))
log("surface json", round((len(surface["cls"]) + len(surface["hgt"])) / 1e6, 2), "MB")

# ---------------------------------------------------------------- slim the visual model
for name, ratio in DECIMATE.items():
    for o in groups.get(name, []):
        m = o.modifiers.new("dec", "DECIMATE")
        m.ratio = ratio
        bpy.ops.object.select_all(action="DESELECT")
        o.select_set(True)
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.modifier_apply(modifier="dec")
for name in ROAD | KERB:
    for o in groups.get(name, []):
        o.name = "Road_" + name
log("decimated; faces now", sum(len(o.data.polygons) for o in bpy.data.objects))

bpy.ops.export_scene.gltf(
    filepath=f"{OUT_DIR}/{NAME}.glb", export_format="GLB", export_apply=True, export_yup=True,
    export_image_format="WEBP", export_image_quality=80, export_cameras=False, export_lights=False,
    export_draco_mesh_compression_enable=True, export_draco_mesh_compression_level=7,
    export_draco_position_quantization=16, export_draco_normal_quantization=10,
    export_draco_texcoord_quantization=12)
log("exported")
