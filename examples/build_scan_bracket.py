# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate the scan-bracket reverse-engineering example — and prove the walkthrough.

Builds a "scanned-ish" L-bracket: an exact 60×40 mm L-section, triangulated and
vertex-jittered like a cleaned-up scan, with two deliberate defects the
walkthrough teaches you to find and handle:

    * a hole in the mesh (missing faces near one corner)  → not watertight
    * a freeform bump on the base                          → fits no primitive

Run headless from the repo root:

    blender --background --python examples/build_scan_bracket.py

This writes ``scan_bracket.blend`` (the starting point for the interactive
walkthrough in REVERSE_WALKTHROUGH.md) and then REPLAYS the documented steps
programmatically — Part Stats, Select Non-Manifold, repair, Fit, Solid
Decompose, export — failing loudly if any documented claim stops being true.
"""

import math
import os
import random
import sys

import bpy
import bmesh
from mathutils import Vector

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

import reverse_mesh  # noqa: E402
from reverse_mesh import occ_export  # noqa: E402

reverse_mesh.register()

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.length_unit = "MILLIMETERS"
scene.unit_settings.scale_length = 0.001

random.seed(20260730)

# --- the true part: an L-bracket, two slabs sharing an edge --------------------
# base slab   60 × 40 × 8 mm   (x: 0..60, y: 0..40, z: 0..8)
# upright     60 ×  8 × 32 mm  (x: 0..60, y: 0..8,  z: 8..40)
BASE = dict(x=60.0, y=40.0, z=8.0)
UPRIGHT = dict(x=60.0, y=8.0, z=32.0)
TRUE_VOLUME = (BASE["x"] * BASE["y"] * BASE["z"]
               + UPRIGHT["x"] * UPRIGHT["y"] * UPRIGHT["z"])  # 34 560 mm³


def slab(name, sx, sy, sz, origin):
    bpy.ops.mesh.primitive_cube_add(size=2.0)  # spans -1..1, so scale = half-extent
    o = bpy.context.active_object
    o.name = name
    o.scale = (sx / 2, sy / 2, sz / 2)
    o.location = (origin[0] + sx / 2, origin[1] + sy / 2, origin[2] + sz / 2)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return o


base = slab("base", BASE["x"], BASE["y"], BASE["z"], (0, 0, 0))
up = slab("upright", UPRIGHT["x"], UPRIGHT["y"], UPRIGHT["z"], (0, 0, BASE["z"]))

union = base.modifiers.new("union", "BOOLEAN")
union.operation = "UNION"
union.object = up
bpy.context.view_layer.objects.active = base
bpy.ops.object.modifier_apply(modifier="union")
bpy.data.objects.remove(up, do_unlink=True)
bracket = base
bracket.name = "ScanBracket"
bracket.data.name = "ScanBracket"

# --- make it "scanned": subdivide, triangulate, jitter -------------------------
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.subdivide(number_cuts=15)
bpy.ops.mesh.quads_convert_to_tris()
bpy.ops.object.mode_set(mode="OBJECT")

JITTER = 0.02  # mm — scan noise well inside the default 2% fit tolerance
me = bracket.data
for v in me.vertices:
    v.co += Vector((random.uniform(-JITTER, JITTER),
                    random.uniform(-JITTER, JITTER),
                    random.uniform(-JITTER, JITTER)))

# --- defect 1: a freeform blob on the base top (fits NO primitive) -------------
# A sharp-rimmed rippled plateau around (42, 26) — think weld splatter or a
# scan artefact. The rim crease makes it segment as its own region, and the
# ripple keeps every primitive above tolerance: the fitter must SKIP it and
# say so, not invent a plausible surface.
BUMP_C = Vector((42.0, 26.0, BASE["z"]))
BUMP_R = 10.0
for v in me.vertices:
    d = (Vector((v.co.x, v.co.y, BASE["z"])) - BUMP_C).length
    if d < BUMP_R - 1.0 and abs(v.co.z - BASE["z"]) < 1.0:
        # Raised saddle: smooth (one region) but neither plane, sphere,
        # cylinder, cone nor torus gets within the 2% fit tolerance.
        v.co.z += 4.0 + 0.06 * (v.co.x - BUMP_C.x) * (v.co.y - BUMP_C.y)

# --- defect 2: a hole in the scan (missing faces near a corner) ----------------
bm = bmesh.new()
bm.from_mesh(me)
bm.faces.ensure_lookup_table()
HOLE_C = Vector((15.0, 22.0, 0.0))
victims = [f for f in bm.faces
           if (f.calc_center_median() - HOLE_C).length < 5.0
           and f.calc_center_median().z < 0.5]
if not victims:
    raise SystemExit("generator bug: no faces found for the scan hole")
bmesh.ops.delete(bm, geom=victims, context="FACES")
bm.to_mesh(me)
bm.free()
n_deleted = len(victims)
print(f"[bracket] scan defects: {n_deleted} faces removed at the corner, "
      f"bump at ({BUMP_C.x:.0f}, {BUMP_C.y:.0f})")

bracket.color = (0.75, 0.75, 0.80, 1.0)
scene.reverse.last_report = ""

blend_out = os.path.join(REPO, "examples", "scan_bracket.blend")
bpy.ops.wm.save_as_mainfile(filepath=blend_out)
print(f"[bracket] BLEND -> {blend_out}  (the walkthrough starts here)")


# ==============================================================================
# Replay the walkthrough (REVERSE_WALKTHROUGH.md) and verify every claim.
# ==============================================================================
def step(n, text):
    print(f"[bracket] step {n}: {text}")


def die(msg):
    print(f"[bracket] WALKTHROUGH CLAIM BROKEN: {msg}")
    sys.exit(1)


bpy.context.view_layer.objects.active = bracket
bracket.select_set(True)

# Step 1 — Part Stats says the scan is not watertight.
step(1, "Part Stats on the raw scan")
bpy.ops.reverse.part_stats()
stats = scene.reverse.last_stats
if "Watertight: NO" not in stats:
    die(f"raw scan should not be watertight:\n{stats}")
print("          " + next(l for l in stats.splitlines() if "Watertight" in l))

# Step 2 — Select Non-Manifold finds the hole; Fill Holes repairs it.
step(2, "Select Non-Manifold → repair with Fill Holes")
if bpy.ops.reverse.select_non_manifold() != {"FINISHED"}:
    die("Select Non-Manifold refused the holed scan")
bpy.ops.mesh.fill_holes(sides=0)
bpy.ops.mesh.quads_convert_to_tris()
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.reverse.part_stats()
stats = scene.reverse.last_stats
if "Watertight: YES" not in stats:
    die(f"scan should be watertight after Fill Holes:\n{stats}")
vol_line = next(l for l in stats.splitlines() if l.startswith("Volume"))
print("          watertight after repair · " + vol_line)

# Step 3a — Fit everything: the 8 flats come back as planes; the scan noise
# around the blob fits only as small fragments — the summary states the totals.
step(3, "select all faces → Fit: the flats become planes")
import reverse_mesh.operators as _ops  # noqa: E402
_summary = {}
_orig_fit_summary = _ops.fit_summary


def _spy_fit_summary(*a, **k):
    lvl, msg = _orig_fit_summary(*a, **k)
    _summary["msg"] = msg
    return lvl, msg


_ops.fit_summary = _spy_fit_summary
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
n_before = len(scene.reverse.features)
scene.reverse.primitive_type = "AUTO"
scene.reverse.segment_regions = True
bpy.ops.reverse.fit_selection()
bpy.ops.object.mode_set(mode="OBJECT")
_ops.fit_summary = _orig_fit_summary
fitted = list(scene.reverse.features[n_before:])
kinds = sorted(f.kind for f in fitted)
n_planes = sum(1 for k in kinds if k == "PLANE")
print(f"          fitted {len(fitted)} regions ({n_planes} planes)")
print(f"          summary: {_summary.get('msg', '')}")
if n_planes < 8:
    die(f"the L-bracket's 8 flats should fit as planes, got {kinds}")

# Step 3b — Fit ONLY the blob as one surface: the best primitive is far out
# of tolerance, and the feature must CARRY that warning persistently — a bad
# fit never passes silently.
step(4, "select just the blob → Fit: out of tolerance, status stays on it")
bpy.ops.object.mode_set(mode="EDIT")
ebm = bmesh.from_edit_mesh(bracket.data)
for f in ebm.faces:
    c = f.calc_center_median()
    f.select = ((Vector((c.x, c.y, BASE["z"])) - BUMP_C).length < BUMP_R
                and c.z > BASE["z"] + 0.5)
bmesh.update_edit_mesh(bracket.data)
scene.reverse.segment_regions = False
ret = bpy.ops.reverse.fit_selection()
scene.reverse.segment_regions = True
bpy.ops.object.mode_set(mode="OBJECT")
if ret != {"FINISHED"}:
    die(f"single-region fit of the blob returned {ret}")
blob_feat = scene.reverse.features[-1]
if "deviates" not in blob_feat.status:
    die(f"the blob's bad fit should carry a persistent warning status, "
        f"got {blob_feat.status!r}")
print(f"          {blob_feat.summary}")
print(f"          status: {blob_feat.status}")

# Step 5 — the fitted planes ARE the measurements: read the slab faces'
# offsets back and check they recover the true dimensions through the noise.
step(5, "read dimensions off the fitted planes (recovered through the noise)")
import numpy as np  # noqa: E402

offsets = {0: [], 1: [], 2: []}
for f in scene.reverse.features:
    if f.kind != "PLANE":
        continue
    o = bpy.data.objects.get(f.object_name)
    if o is None:
        continue
    p = o["reverse"]
    if 4.0 * p["half_u"] * p["half_v"] < 400.0:   # noise fragments are small
        continue
    n = np.array(p["normal"][:], dtype=float)
    axis = int(np.argmax(np.abs(n)))
    if abs(n[axis]) < 0.99:
        continue
    offsets[axis].append(float(np.array(p["point"][:], dtype=float)[axis]))
for ax in offsets:
    offsets[ax] = sorted(offsets[ax])
print(f"          x planes at {[f'{v:.2f}' for v in offsets[0]]}")
print(f"          y planes at {[f'{v:.2f}' for v in offsets[1]]}")
print(f"          z planes at {[f'{v:.2f}' for v in offsets[2]]}")
NOMINAL = {0: [0.0, 60.0], 1: [0.0, 8.0, 40.0], 2: [0.0, 8.0, 40.0]}
for ax, want in NOMINAL.items():
    got = offsets[ax]
    if len(got) != len(want) or any(abs(g - w) > 0.15 for g, w in zip(got, want)):
        die(f"axis {ax}: fitted plane offsets {got} should recover {want} "
            "within the scan noise")
print("          all 8 slab faces recovered to better than 0.15 mm")

# Step 6 — rebuild the part from the measurements as two Box features and
# export them merged into one solid.
step(6, "build the two slabs from the measurements → Export STEP, Merge on")
bpy.ops.reverse.clear_features()
from reverse_mesh import build  # noqa: E402
from reverse_mesh.fitting.common import FitResult  # noqa: E402
from reverse_mesh.fitting.primitives import summarize  # noqa: E402

(x0, x1), (y0, y8, y40), (z0, z8, z40) = (offsets[0], offsets[1], offsets[2])
slabs = [
    ("Base", {"center": [(x0 + x1) / 2, (y0 + y40) / 2, (z0 + z8) / 2],
              "ax": [1, 0, 0], "ay": [0, 1, 0], "az": [0, 0, 1],
              "hx": (x1 - x0) / 2, "hy": (y40 - y0) / 2, "hz": (z8 - z0) / 2}),
    ("Upright", {"center": [(x0 + x1) / 2, (y0 + y8) / 2, (z8 + z40) / 2],
                 "ax": [1, 0, 0], "ay": [0, 1, 0], "az": [0, 0, 1],
                 "hx": (x1 - x0) / 2, "hy": (y8 - y0) / 2, "hz": (z40 - z8) / 2}),
]
built_volume = 0.0
for name, params in slabs:
    result = FitResult(kind="BOX", rms=0.0, max_error=0.0, params=params,
                       summary=summarize("BOX", params))
    obj = build.build_object(bpy.context, result, segments=48,
                             operation="ADD", cut_mode="THROUGH")
    data = {k: obj["reverse"][k] for k in obj["reverse"].keys()}
    data["group"] = "BUILD"
    obj["reverse"] = data
    obj.name = name
    item = scene.reverse.features.add()
    item.kind, item.summary, item.object_name = "BOX", result.summary, obj.name
    item.operation, item.cut_mode, item.group = "ADD", "THROUGH", "BUILD"
    built_volume += 8 * params["hx"] * params["hy"] * params["hz"]

step_out = os.path.join(REPO, "examples", "scan_bracket.step")
if occ_export.is_available():
    if bpy.ops.reverse.export_step(filepath=step_out, unit="MM", backend="OCCT",
                                   group_filter="BUILD",
                                   merge_solids=True) != {"FINISHED"}:
        die("OCCT export of the rebuilt part failed")
    print(f"          STEP -> {step_out}")
    print("          report:\n" + "\n".join(
        "            " + l for l in scene.reverse.last_report.splitlines()))
else:
    print("          OCCT kernel not installed — skipped the export leg "
          "(install it from the Reverse panel to run this step)")

print(f"[bracket] CAD volume from measured dims {built_volume:.0f} mm³ · "
      f"true part {TRUE_VOLUME:.0f} mm³ (scan measured slightly over — "
      "the blob artefact is still on it)")
if abs(built_volume - TRUE_VOLUME) > 0.01 * TRUE_VOLUME:
    die(f"rebuilt volume {built_volume:.0f} should match the true "
        f"{TRUE_VOLUME:.0f} mm³ within 1%")
print("SCAN BRACKET BUILD OK")
