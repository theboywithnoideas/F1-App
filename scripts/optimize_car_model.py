"""Slims a downloaded F1 car .glb for Race Mode and splits out wheels and wings.

Run:  blender -b -P scripts/optimize_car_model.py -- <in.glb> <out.glb> [target_tris] [tex_px] [preview.png]

- Scales/rotates the car to the game's axes (+X forward, Z up in Blender), length ≈ 5.6 m, sitting on the ground.
- Decimates to ~target_tris triangles and shrinks textures to tex_px (keeps materials/liveries).
- Splits geometry into Body, FrontWing, RearWing, Wheel_FL/FR/RL/RR (by position) so wings can detach and
  wheels spin, with each wheel's origin at its hub.
"""
import math
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]
TARGET = int(argv[2]) if len(argv) > 2 else 40000
TEX = int(argv[3]) if len(argv) > 3 else 512
PREVIEW = argv[4] if len(argv) > 4 else None

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=SRC)
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
for o in bpy.context.scene.objects:
    o.select_set(o in meshes)
bpy.context.view_layer.objects.active = meshes[0]
if len(meshes) > 1:
    bpy.ops.object.join()
car = bpy.context.view_layer.objects.active
# bake transforms (and drop parents) so vertex coords are world coords
bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
for o in list(bpy.context.scene.objects):
    if o is not car:
        bpy.data.objects.remove(o)

me = car.data
co = [v.co.copy() for v in me.vertices]
mn = Vector((min(c.x for c in co), min(c.y for c in co), min(c.z for c in co)))
mx = Vector((max(c.x for c in co), max(c.y for c in co), max(c.z for c in co)))
size = mx - mn
print("bbox", tuple(round(v, 3) for v in mn), tuple(round(v, 3) for v in mx))
# the long axis is the car's length, the shortest is height
axes = sorted(range(3), key=lambda i: size[i])
up, side, fwd = axes[0], axes[1], axes[2]
# which end is the front? the front wing end is lower/flatter: compare mean height of verts in each end 15 %
L = size[fwd]
end_a = [c for c in co if c[fwd] < mn[fwd] + 0.15 * L]
end_b = [c for c in co if c[fwd] > mx[fwd] - 0.15 * L]
mean_h = lambda vs: sum(c[up] for c in vs) / max(len(vs), 1)
front_is_max = mean_h(end_b) < mean_h(end_a)          # rear wing end is taller
basis = Matrix.Identity(3)
rows = [[0, 0, 0] for _ in range(3)]
rows[0][fwd] = 1 if front_is_max else -1               # new X = forward
rows[2][up] = 1                                        # new Z = up
rows[1] = list(Vector(rows[2]).cross(Vector(rows[0])))  # new Y = left (right-handed)
R = Matrix(rows).to_4x4()
s = 5.6 / L
centre = (mn + mx) / 2
M = Matrix.Scale(s, 4) @ R @ Matrix.Translation(-centre)
me.transform(M)
co = [v.co for v in me.vertices]
zmin = min(c.z for c in co)
me.transform(Matrix.Translation((0, 0, -zmin)))
me.update()

# decimate
tris = sum(len(p.vertices) - 2 for p in me.polygons)
ratio = min(1.0, TARGET / max(tris, 1))
print("triangles", tris, "-> ratio", round(ratio, 3))
if ratio < 1:
    mod = car.modifiers.new("dec", "DECIMATE")
    mod.ratio = ratio
    mod.use_collapse_triangulate = True
    bpy.ops.object.modifier_apply(modifier=mod.name)

# shrink textures
for img in bpy.data.images:
    if img.size[0] > TEX or img.size[1] > TEX:
        w, h = img.size
        k = TEX / max(w, h)
        img.scale(max(1, int(w * k)), max(1, int(h * k)))

# find wheels: the 4 lowest-reaching clusters at the corners. Use bounds of the car.
co = [v.co for v in car.data.vertices]
xs = [c.x for c in co]
xmin, xmax = min(xs), max(xs)
ymax = max(abs(c.y) for c in co)
zmax = max(c.z for c in co)
# wheel radius ≈ 0.36 * scale-free: estimate from the car height (~0.97 m on a 5.6 m car)
# locate axles: vertices low (z<0.08) and wide (|y|>0.55*ymax) → tyre contact patches
low = [c for c in co if c.z < 0.06 and abs(c.y) > 0.5 * ymax]
fx = [c.x for c in low if c.x > 0]
rx = [c.x for c in low if c.x < 0]
front_x = sum(fx) / len(fx) if fx else 1.9
rear_x = sum(rx) / len(rx) if rx else -1.7
wy = sum(abs(c.y) for c in low) / max(len(low), 1)
print("axles", round(front_x, 3), round(rear_x, 3), "track/2", round(wy, 3))
# line the axles up with the physics model (front +1.95, rear -1.65 → midpoint +0.15)
shift = 0.15 - (front_x + rear_x) / 2
car.data.transform(Matrix.Translation((shift, 0, 0)))
car.data.update()
front_x, rear_x = front_x + shift, rear_x + shift
print("shifted", round(shift, 3), "axles now", round(front_x, 3), round(rear_x, 3))

bm = bmesh.new()
bm.from_mesh(car.data)
bm.faces.ensure_lookup_table()
groups = {k: [] for k in ("Body", "FrontWing", "RearWing", "Wheel_FL", "Wheel_FR", "Wheel_RL", "Wheel_RR")}
R_W = 0.43   # generous wheel radius for selection
for f in bm.faces:
    c = f.calc_center_median()
    name = "Body"
    for wn, ax, sy in (("Wheel_FL", front_x, 1), ("Wheel_FR", front_x, -1), ("Wheel_RL", rear_x, 1), ("Wheel_RR", rear_x, -1)):
        if math.hypot(c.x - ax, c.z - 0.36) < R_W and sy * c.y > wy - 0.25 and sy * c.y < wy + 0.30:
            name = wn
            break
    else:
        if c.x > front_x + 0.42 and c.z < 0.40:
            name = "FrontWing"
        elif c.x < rear_x - 0.30 and c.z > 0.55:
            name = "RearWing"
    groups[name].append(f.index)


def extract(name, idxs):
    b2 = bmesh.new()
    b2.from_mesh(car.data)
    b2.faces.ensure_lookup_table()
    keep = set(idxs)
    bmesh.ops.delete(b2, geom=[f for f in b2.faces if f.index not in keep], context="FACES")
    bmesh.ops.delete(b2, geom=[v for v in b2.verts if not v.link_faces], context="VERTS")
    m2 = bpy.data.meshes.new(name + "Mesh")
    b2.to_mesh(m2)
    b2.free()
    for mat in car.data.materials:
        m2.materials.append(mat)
    o = bpy.data.objects.new(name, m2)
    bpy.context.scene.collection.objects.link(o)
    # origin: hub for wheels, part centre for wings
    vs = [v.co for v in m2.vertices]
    if vs:
        cmin = Vector((min(v.x for v in vs), min(v.y for v in vs), min(v.z for v in vs)))
        cmax = Vector((max(v.x for v in vs), max(v.y for v in vs), max(v.z for v in vs)))
        org = (cmin + cmax) / 2
        m2.transform(Matrix.Translation(-org))
        o.location = org
    return o, len(m2.polygons)


bm.free()
parts = {}
for name, idxs in groups.items():
    o, n = extract(name, idxs)
    parts[name] = o
    print("part", name, n, "faces at", tuple(round(v, 2) for v in o.location))
bpy.data.objects.remove(car)
# drop unused material slots per part (smaller file)
for o in parts.values():
    used = {p.material_index for p in o.data.polygons}
    for i in reversed(range(len(o.data.materials))):
        if i not in used:
            o.data.materials.pop(index=i)

bpy.ops.export_scene.gltf(filepath=OUT, export_format="GLB", export_apply=True, export_yup=True,
                          export_image_format="JPEG", export_jpeg_quality=80, export_cameras=False,
                          export_lights=False)
print("EXPORTED", OUT)

if PREVIEW:
    scene = bpy.context.scene
    cam = bpy.data.objects.new("Cam", bpy.data.cameras.new("Cam"))
    scene.collection.objects.link(cam)
    cam.location = (5.4, 4.4, 2.4)
    cam.rotation_euler = (Vector((0.2, 0, 0.35)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.lens = 38
    scene.camera = cam
    scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE"
    world = bpy.data.worlds.new("W")
    world.color = (0.6, 0.65, 0.7)
    scene.world = world
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy = 4
    sun.rotation_euler = (0.7, 0.2, 0.9)
    scene.collection.objects.link(sun)
    scene.render.resolution_x, scene.render.resolution_y = 1200, 700
    scene.render.filepath = PREVIEW
    bpy.ops.render.render(write_still=True)
    print("PREVIEW", PREVIEW)
