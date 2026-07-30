# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender background smoke test: register the add-on and fit a real mesh.

Run with:
    blender --background --python reverse_mesh/tests/blender_smoke.py
Exits non-zero on failure.
"""

import os
import sys

import bpy
import bmesh

# Make the parent of the package importable, then import as a package so the
# relative imports inside the add-on resolve.
PKG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(PKG_DIR))

import reverse_mesh  # noqa: E402


def fail(msg):
    print(f"[FAIL] {msg}")
    sys.exit(1)


def expect_refused(call, what):
    """Run an operator expected to refuse the export.

    ``bpy.ops`` raises RuntimeError when an operator reports ``{'ERROR'}``, so a
    refusal reaches a script either as that exception or as ``{'CANCELLED'}``;
    both count.
    """
    try:
        res = call()
    except RuntimeError:
        return
    if res != {"CANCELLED"}:
        fail(f"{what} returned {res} (expected a refusal)")


def main():
    reverse_mesh.register()
    print("[ok] registered")

    # Clean scene, add a cylinder primitive (a genuine analytic shape to recover).
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_cylinder_add(radius=2.0, depth=6.0, vertices=64)
    obj = bpy.context.active_object

    # Edit mode. First check Select Similar (#9): one side quad must grow to the
    # whole wall (64 side quads) without leaking onto the two n-gon caps.
    bpy.ops.object.mode_set(mode="EDIT")
    bm = bmesh.from_edit_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    for f in bm.faces:
        f.select_set(False)
    seed = next(f for f in bm.faces if len(f.verts) == 4)
    seed.select_set(True)
    bm.faces.active = seed
    bmesh.update_edit_mesh(obj.data)
    if bpy.ops.reverse.select_similar() != {"FINISHED"}:
        fail("select_similar operator failed")
    bm = bmesh.from_edit_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    grown = [f for f in bm.faces if f.select]
    if len(grown) != 64 or any(len(f.verts) != 4 for f in grown):
        fail(f"select_similar grew to {len(grown)} faces (expected 64 side quads, no caps)")
    print(f"[ok] select-similar grew one face → {len(grown)} wall faces (caps excluded)")

    # Now select only the side faces (exclude the two n-gon caps) to fit.
    for f in bm.faces:
        f.select_set(len(f.verts) == 4)  # side quads only
    bmesh.update_edit_mesh(obj.data)

    settings = bpy.context.scene.reverse
    settings.primitive_type = "CYLINDER"
    settings.create_object = True

    result = bpy.ops.reverse.fit_selection()
    if result != {"FINISHED"}:
        fail(f"operator returned {result}")

    feats = bpy.context.scene.reverse.features
    if len(feats) != 1:
        fail(f"expected 1 feature, got {len(feats)}")
    item = feats[0]
    print(f"[ok] fitted {item.kind}: {item.summary}  rms={item.rms:.3e}")

    if item.kind != "CYLINDER":
        fail(f"expected CYLINDER, got {item.kind}")
    if item.rms > 1e-4:
        fail(f"cylinder RMS too high: {item.rms}")
    created = bpy.data.objects.get(item.object_name)
    if created is None:
        fail("clean object was not created")
    if "reverse" not in created:
        fail("fit params not stored on created object")
    params = created["reverse"]
    if abs(params["radius"] - 2.0) > 1e-3:
        fail(f"recovered radius {params['radius']} != 2.0")

    print(f"[ok] created object '{created.name}' with stored params radius={params['radius']:.4f}")

    # AUTO path should also identify the cylinder.
    settings.primitive_type = "AUTO"
    bpy.ops.reverse.fit_selection()
    autofeat = bpy.context.scene.reverse.features[-1]
    if autofeat.kind != "CYLINDER":
        fail("AUTO did not detect cylinder")
    # Fit confidence (#2): AUTO records a winner-first runner-up summary.
    if not autofeat.runner_up.startswith("CYLINDER") or "|" not in autofeat.runner_up:
        fail(f"runner-up summary missing/malformed: '{autofeat.runner_up}'")
    print(f"[ok] AUTO detected CYLINDER · confidence: {autofeat.runner_up}")

    # Dimension snapping (#3): with snap on, the r≈2 fit must store exactly 2.0.
    settings.primitive_type = "CYLINDER"
    settings.snap_enabled = True
    settings.snap_preset = "0.5"
    bpy.ops.reverse.fit_selection()
    snapfeat = bpy.context.scene.reverse.features[-1]
    snapobj = bpy.data.objects.get(snapfeat.object_name)
    if snapobj["reverse"]["radius"] != 2.0:
        fail(f"snap did not land radius on 2.0: {snapobj['reverse']['radius']}")
    print(f"[ok] snapping stored exact radius {snapobj['reverse']['radius']}")
    settings.snap_enabled = False

    # Fit-quality heatmap (#1): fitting with it on registers overlay geometry;
    # switching it off clears the overlay.
    from reverse_mesh import overlay as _ov
    settings.show_heatmap = True
    bpy.ops.reverse.fit_selection()
    if not any(k.startswith("heatmap:") for k in _ov.active_keys()):
        fail("heatmap on: no overlay was registered after a fit")
    print(f"[ok] heatmap overlay registered ({len(_ov.active_keys())} key(s))")
    settings.show_heatmap = False        # update callback clears it
    if any(k.startswith("heatmap:") for k in _ov.active_keys()):
        fail("heatmap off: overlay was not cleared")
    print("[ok] heatmap cleared when toggled off")

    # Fillet (#5): a 90° arc of a cylinder wall fits as a trimmed partial cylinder.
    import math as _math
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.mesh.primitive_cylinder_add(radius=1.5, depth=4.0, vertices=48,
                                        location=(0.0, 30.0, 0.0))
    fobj = bpy.context.active_object
    bpy.ops.object.mode_set(mode="EDIT")
    fbm = bmesh.from_edit_mesh(fobj.data)
    fbm.faces.ensure_lookup_table()
    for f in fbm.faces:
        c = f.calc_center_median()                    # local coords (origin-centred)
        ang = _math.atan2(c.y, c.x)                   # face angle about the cylinder axis
        f.select_set(len(f.verts) == 4 and -0.05 <= ang <= _math.pi / 2 + 0.05)
    bmesh.update_edit_mesh(fobj.data)
    settings.primitive_type = "FILLET"
    settings.segment_regions = False
    if bpy.ops.reverse.fit_selection() != {"FINISHED"}:
        fail("fillet fit failed")
    bpy.ops.object.mode_set(mode="OBJECT")
    ffeat = bpy.context.scene.reverse.features[-1]
    fco = bpy.data.objects.get(ffeat.object_name)
    span = _math.degrees(fco["reverse"]["u_max"] - fco["reverse"]["u_min"])
    if ffeat.kind != "FILLET" or abs(fco["reverse"]["radius"] - 1.5) > 1e-2 or not (70 < span < 110):
        fail(f"fillet fit wrong: {ffeat.kind} r={fco['reverse']['radius']:.3f} span={span:.1f}°")
    print(f"[ok] fillet fit: r={fco['reverse']['radius']:.3f} span={span:.0f}° ({ffeat.summary})")
    settings.primitive_type = "AUTO"

    # Torus: whole-mesh fit through the same pipeline.
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.mesh.primitive_torus_add(major_radius=5.0, minor_radius=1.2,
                                     major_segments=64, minor_segments=24)
    tor = bpy.context.active_object
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    settings.primitive_type = "TORUS"
    if bpy.ops.reverse.fit_selection() != {"FINISHED"}:
        fail("torus fit failed")
    tfeat = bpy.context.scene.reverse.features[-1]
    print(f"[ok] fitted {tfeat.kind}: {tfeat.summary}  rms={tfeat.rms:.3e}")
    if tfeat.kind != "TORUS" or tfeat.rms > 1e-3:
        fail(f"torus fit poor: {tfeat.kind} rms={tfeat.rms}")
    tobj = bpy.data.objects.get(tfeat.object_name)
    if abs(tobj["reverse"]["major_radius"] - 5.0) > 1e-2:
        fail(f"torus major radius {tobj['reverse']['major_radius']} != 5.0")
    print(f"[ok] torus R={tobj['reverse']['major_radius']:.4f} r={tobj['reverse']['minor_radius']:.4f}")
    bpy.ops.object.mode_set(mode="OBJECT")

    # Cube with segmentation must become 6 planes, not one sphere.
    n_before = len(bpy.context.scene.reverse.features)
    bpy.ops.mesh.primitive_cube_add(size=2.0)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    settings.primitive_type = "AUTO"
    settings.segment_regions = True
    settings.segment_angle = 20.0
    if bpy.ops.reverse.fit_selection() != {"FINISHED"}:
        fail("cube segmentation fit failed")
    new = bpy.context.scene.reverse.features[n_before:]
    kinds = [f.kind for f in new]
    print(f"[ok] cube segmented into {len(new)} regions: {kinds}")
    if len(kinds) != 6 or any(k != "PLANE" for k in kinds):
        fail(f"expected 6 planes, got {kinds}")
    print("[ok] cube → 6 planes (not a sphere)")

    # Regions the fitter cannot explain used to vanish from the count, so a
    # partial result read as a complete one. The summary must state both numbers.
    from reverse_mesh.operators import fit_summary

    class _R:
        def __init__(self, kind):
            self.kind, self.rms, self.rel_rms = kind, 1e-9, 1e-9
            self.summary = f"{kind} x"

    lvl, msg = fit_summary([_R("PLANE")] * 4, 1, 1, 0.02)
    if lvl != {"WARNING"} or "4 of 6 regions" not in msg:
        fail(f"dropped regions not reported as '4 of 6': {lvl} {msg!r}")
    if "1 too small" not in msg or "1 no primitive within tolerance" not in msg:
        fail(f"dropped-region reasons missing: {msg!r}")
    lvl, msg = fit_summary([_R("PLANE")] * 6, 0, 0, 0.02)
    if lvl != {"INFO"} or "6 regions" not in msg or "of" in msg.split(":")[0]:
        fail(f"complete fit should not mention a shortfall: {msg!r}")
    lvl, msg = fit_summary([_R("CYLINDER")], 0, 1, 0.02)
    if lvl != {"WARNING"} or "1 of 2 regions" not in msg:
        fail(f"single fit with a drop must still report the shortfall: {msg!r}")
    print("[ok] fit summary names dropped regions ('4 of 6 … skipped')")

    # Same principle for solid decompose: open edges corrupt the SDF signs, so
    # the summary must flag them and point at the remediation.
    from reverse_mesh.operators import solid_summary
    lvl, msg = solid_summary(3, 0.93, 5, 0.8)
    if lvl != {"WARNING"} or "5 open edge(s)" not in msg:
        fail(f"open edges not flagged in solid summary: {lvl} {msg!r}")
    if "Select Non-Manifold" not in msg:
        fail(f"solid summary does not point at the remediation: {msg!r}")
    lvl, msg = solid_summary(3, 0.93, 0, 0.8)
    if lvl != {"INFO"} or "open edge" in msg:
        fail(f"clean decompose should not mention open edges: {lvl} {msg!r}")
    print("[ok] solid summary flags open edges and names the fix")

    bpy.ops.object.mode_set(mode="OBJECT")

    # Extrude (#12a): a hexagonal prism fits as an extruded 6-line profile —
    # through AUTO (the face-centroid gate must reject the vertex-coincident
    # sphere) and rms at machine precision.
    nx = len(bpy.context.scene.reverse.features)
    bpy.ops.mesh.primitive_cylinder_add(vertices=6, radius=1.0, depth=2.0,
                                        location=(0.0, -30.0, 0.0))
    hexobj = bpy.context.active_object
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    settings.primitive_type = "AUTO"
    settings.segment_regions = False
    if bpy.ops.reverse.fit_selection() != {"FINISHED"}:
        fail("extrude fit failed")
    xfeat = bpy.context.scene.reverse.features[nx]
    if xfeat.kind != "EXTRUDE" or xfeat.rms > 1e-6:
        fail(f"hex prism should AUTO-fit as EXTRUDE, got {xfeat.kind} rms={xfeat.rms}")
    xobj = bpy.data.objects.get(xfeat.object_name)
    prof = [list(r) for r in xobj["reverse"]["profile"]]
    if len(prof) != 6 or any(r[0] != 0.0 for r in prof):
        fail(f"hex profile should be 6 LINE rows, got {len(prof)}")
    if abs(xobj["reverse"]["height"] - 2.0) > 1e-6:
        fail(f"extrude height {xobj['reverse']['height']} != 2.0")
    print(f"[ok] hex prism → {xfeat.summary} rms={xfeat.rms:.2e}")
    bpy.ops.object.mode_set(mode="OBJECT")

    # Extrude (#12b): forward-built N-gon prism with live radius edit.
    if bpy.ops.reverse.add_primitive(kind="EXTRUDE", sides=8, radius=1.5,
                                     height=3.0) != {"FINISHED"}:
        fail("forward extrude add failed")
    bobj = bpy.context.active_object
    data = bobj["reverse"]
    if data["kind"] != "EXTRUDE" or len(data["profile"]) != 8:
        fail(f"built extrude wrong: {data['kind']} rows={len(data['profile'])}")
    bobj.reverse_build.radius = 2.5                      # live edit → profile refresh
    import math as _m2
    r_new = _m2.hypot(bobj["reverse"]["profile"][0][1], bobj["reverse"]["profile"][0][2])
    if abs(r_new - 2.5) > 1e-9:
        fail(f"profile did not follow radius edit: {r_new} != 2.5")
    print("[ok] forward extrude: 8-gon prism built, profile follows radius edit")

    # Revolve (#14a): a closed cylinder mesh fits as a solid of revolution when
    # chosen explicitly (REVOLVE never participates in AUTO).
    nr = len(bpy.context.scene.reverse.features)
    bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=1.2, depth=2.5,
                                        location=(0.0, -40.0, 0.0))
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    settings.primitive_type = "REVOLVE"
    if bpy.ops.reverse.fit_selection() != {"FINISHED"}:
        fail("revolve fit failed")
    rfeat = bpy.context.scene.reverse.features[nr]
    if rfeat.kind != "REVOLVE" or rfeat.rms > 1e-6:
        fail(f"cylinder should fit as REVOLVE, got {rfeat.kind} rms={rfeat.rms}")
    robj = bpy.data.objects.get(rfeat.object_name)
    rprof = [list(r) for r in robj["reverse"]["profile"]]
    if len(rprof) != 4:
        fail(f"revolve profile should be 4 rows (rect + axis closure), got {len(rprof)}")
    print(f"[ok] cylinder → {rfeat.summary} rms={rfeat.rms:.2e}")
    bpy.ops.object.mode_set(mode="OBJECT")
    settings.primitive_type = "AUTO"

    # Revolve (#14b): forward-built ring (washer) with live radius edit.
    if bpy.ops.reverse.add_primitive(kind="REVOLVE", radius1=1.0, radius2=2.0,
                                     height=0.5) != {"FINISHED"}:
        fail("forward revolve add failed")
    ring = bpy.context.active_object
    if ring["reverse"]["kind"] != "REVOLVE" or len(ring["reverse"]["profile"]) != 4:
        fail("built ring wrong")
    # Stay below r=2: the unit-scale block later keys on the r=2 cylinder
    # being the largest CYLINDRICAL_SURFACE in the scene's export.
    ring.reverse_build.radius2 = 1.8
    r_out = max(max(r[1], r[3]) for r in ring["reverse"]["profile"])
    if abs(r_out - 1.8) > 1e-6:      # FloatProperty is single-precision
        fail(f"ring profile did not follow radius edit: {r_out} != 1.8")
    print("[ok] forward revolve: ring built, profile follows radius edit")

    # Part Inspector (#16): stats on a closed vs an open mesh.
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0.0, -50.0, 0.0))
    cube = bpy.context.active_object
    if bpy.ops.reverse.part_stats() != {"FINISHED"}:
        fail("part_stats on a cube failed")
    stats = bpy.context.scene.reverse.last_stats
    if "Watertight: YES" not in stats:
        fail(f"closed cube not reported watertight:\n{stats}")
    # A 2×2×2 cube: bbox 2×2×2, volume 8 (scene is metric mm here → 'mm').
    if "8" not in stats or "Volume" not in stats:
        fail(f"cube volume missing from stats:\n{stats}")
    print("[ok] Part Inspector: closed cube → watertight + volume reported")
    # An open box (5 of 6 faces) must report NOT watertight.
    v = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
         (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
    f = [(0, 3, 2, 1), (0, 1, 5, 4), (2, 3, 7, 6),
         (1, 2, 6, 5), (0, 4, 7, 3)]                 # top (+Z) face omitted
    om = bpy.data.meshes.new("OpenBox")
    om.from_pydata(v, [], f)
    om.update()
    open_obj = bpy.data.objects.new("OpenBox", om)
    open_obj.location = (0.0, -55.0, 0.0)
    bpy.context.collection.objects.link(open_obj)
    for o in bpy.context.selected_objects:
        o.select_set(False)
    open_obj.select_set(True)
    bpy.context.view_layer.objects.active = open_obj
    bpy.ops.reverse.part_stats()
    if "Watertight: NO" not in bpy.context.scene.reverse.last_stats:
        fail(f"open mesh not flagged as non-watertight:\n"
             f"{bpy.context.scene.reverse.last_stats}")
    print("[ok] Part Inspector: open mesh flagged NOT watertight")

    # Whole cube, no segmentation: AUTO must now pick a BOX (not torus/sphere).
    n0 = len(bpy.context.scene.reverse.features)
    bpy.ops.mesh.primitive_cube_add(size=2.0)
    bpy.ops.transform.rotate(value=0.6, orient_axis="Z")   # rotate to test orientation
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    settings.primitive_type = "AUTO"
    settings.segment_regions = False
    if bpy.ops.reverse.fit_selection() != {"FINISHED"}:
        fail("box AUTO fit failed")
    bfeat = bpy.context.scene.reverse.features[n0]
    print(f"[ok] rotated cube AUTO → {bfeat.kind}: {bfeat.summary}")
    if bfeat.kind != "BOX":
        fail(f"expected BOX, got {bfeat.kind}")
    bobj = bpy.data.objects.get(bfeat.object_name)
    dims = sorted(round(d, 3) for d in (bobj["reverse"]["hx"], bobj["reverse"]["hy"], bobj["reverse"]["hz"]))
    if dims != [1.0, 1.0, 1.0]:
        fail(f"box half-extents wrong: {dims}")
    print(f"[ok] box half-extents {dims} (rotation recovered)")
    bpy.ops.object.mode_set(mode="OBJECT")

    # Feature stack (#7): reorder, re-fit, remove, and load-time reconcile.
    feats = bpy.context.scene.reverse.features
    n_feats = len(feats)
    if n_feats < 2:
        fail("need at least 2 features to test the stack")
    # Reorder: swap the first two and confirm the order changes.
    k0, k1 = feats[0].kind, feats[1].kind
    bpy.context.scene.reverse.active_feature = 0
    if bpy.ops.reverse.move_feature(direction="DOWN") != {"FINISHED"}:
        fail("move_feature failed")
    if feats[0].kind != k1 or feats[1].kind != k0:
        fail(f"reorder did not swap: {[f.kind for f in feats][:2]}")
    print(f"[ok] feature reorder swapped {k0}↔{k1}")

    # Re-fit: pick a feature with stored source faces and regenerate its object.
    ri = next((i for i, f in enumerate(feats)
               if f.source_object and f.source_faces and f.object_name), None)
    if ri is None:
        fail("no feature carried source faces for re-fit")
    bpy.context.scene.reverse.active_feature = ri
    old_name = feats[ri].object_name
    old_kind = feats[ri].kind
    if bpy.ops.reverse.refit_feature() != {"FINISHED"}:
        fail("refit_feature failed")
    if feats[ri].kind != old_kind:
        fail(f"re-fit changed kind {old_kind}→{feats[ri].kind}")
    if bpy.data.objects.get(old_name) is not None and feats[ri].object_name == old_name:
        fail("re-fit did not rebuild the object")
    print(f"[ok] re-fit regenerated {old_kind} object")

    # Remove: deletes the entry and its clean object.
    bpy.context.scene.reverse.active_feature = ri
    victim = feats[ri].object_name
    if bpy.ops.reverse.remove_feature() != {"FINISHED"}:
        fail("remove_feature failed")
    if len(feats) != n_feats - 1 or bpy.data.objects.get(victim) is not None:
        fail("remove_feature left the entry or object behind")
    print(f"[ok] removed feature + object ({len(feats)} left)")

    # Reconcile: clearing the list then reconciling rebuilds it from objects.
    from reverse_mesh.operators import _reconcile_scene
    n_objs = sum(1 for o in bpy.context.scene.objects
                 if o.type == "MESH" and "reverse" in o)
    feats.clear()
    _reconcile_scene(bpy.context.scene)
    if len(feats) != n_objs:
        fail(f"reconcile rebuilt {len(feats)} features, expected {n_objs} objects")
    print(f"[ok] reconcile rebuilt {len(feats)} features from scene objects")

    # Pattern propagation (#8): three identical cylinders in one mesh. Fit one,
    # propagate, and the other two must be found and fitted.
    bpy.ops.object.mode_set(mode="OBJECT")
    holes = []
    for x in (0.0, 5.0, 10.0):
        bpy.ops.mesh.primitive_cylinder_add(radius=1.0, depth=4.0, vertices=48,
                                            location=(x, -20.0, 0.0))
        holes.append(bpy.context.active_object)
    bpy.ops.object.select_all(action="DESELECT")
    for o in holes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = holes[0]
    bpy.ops.object.join()
    holes_obj = bpy.context.active_object

    bpy.ops.object.mode_set(mode="EDIT")
    hbm = bmesh.from_edit_mesh(holes_obj.data)
    hbm.faces.ensure_lookup_table()
    for f in hbm.faces:
        f.select_set(False)
    seedf = min((f for f in hbm.faces if len(f.verts) == 4),
                key=lambda f: f.calc_center_median().x)
    seedf.select_set(True)
    hbm.faces.active = seedf
    bmesh.update_edit_mesh(holes_obj.data)
    bpy.ops.reverse.select_similar()              # grow to one cylinder wall
    settings.primitive_type = "CYLINDER"
    settings.segment_regions = False
    bpy.ops.reverse.fit_selection()               # records the seed feature
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.scene.reverse.active_feature = len(feats) - 1
    before_prop = len(feats)
    if bpy.ops.reverse.propagate_pattern() != {"FINISHED"}:
        fail("propagate_pattern failed")
    made = len(feats) - before_prop
    if made != 2:
        fail(f"pattern propagation created {made} holes, expected 2")
    print(f"[ok] pattern propagation found {made} matching holes from 1 seed")

    # Thread tagging (#12): set a thread spec on a cylinder feature; it must
    # round-trip onto the object and into the exported STEP.
    cyl_feat = next((f for f in feats if f.kind == "CYLINDER" and f.object_name), None)
    if cyl_feat is None:
        fail("no cylinder feature to thread-tag")
    cyl_feat.thread_spec = "M8x1.25"               # fires the update callback
    cyl_obj = bpy.data.objects.get(cyl_feat.object_name)
    if cyl_obj["reverse"].get("thread_spec") != "M8x1.25":
        fail("thread spec did not round-trip onto the object")
    print("[ok] thread spec tagged and stored on object")

    # Counterbore preset (#6): params round-trip onto the object for OCCT export.
    cyl_feat.hole_preset = "COUNTERBORE"
    cyl_feat.cbore_radius = 1.5
    cyl_feat.cbore_depth = 1.0
    if cyl_obj["reverse"].get("hole_preset") != "COUNTERBORE" \
            or abs(cyl_obj["reverse"].get("cbore_radius", 0) - 1.5) > 1e-6:
        fail("counterbore preset did not round-trip onto the object")
    cyl_feat.hole_preset = "NONE"     # clearing removes the keys
    if "hole_preset" in cyl_obj["reverse"]:
        fail("clearing hole preset left keys on the object")
    print("[ok] counterbore preset round-trips and clears")

    # STEP export of everything fitted so far.
    out = os.path.join(os.path.dirname(__file__), "smoke_export.step")
    n_reverse = sum(1 for o in bpy.context.scene.objects if "reverse" in o)
    res = bpy.ops.reverse.export_step(filepath=out, unit="MM", write_pmi_sidecar=True)
    if res != {"FINISHED"}:
        fail(f"STEP export returned {res}")
    # PMI sidecar (#11a) must be written alongside the STEP.
    pmi_json = out[:-len(".step")] + ".pmi.json"
    if not os.path.exists(pmi_json) or os.path.getsize(pmi_json) < 50:
        fail("PMI sidecar .pmi.json missing or empty")
    import json as _json
    with open(pmi_json) as f:
        pmi = _json.load(f)
    if not pmi.get("features"):
        fail("PMI sidecar has no features")
    print(f"[ok] PMI sidecar written ({len(pmi['features'])} features, "
          f"{len(pmi.get('relationships', []))} relationships)")
    if not os.path.exists(out) or os.path.getsize(out) < 500:
        fail("STEP file missing or too small")
    with open(out) as f:
        head = f.read(4000)
    if "ISO-10303-21" not in head or "AP242_MANAGED_MODEL_BASED_3D_ENGINEERING_MIM_LF" not in head:
        fail("STEP file missing AP242 header")
    print(f"[ok] exported STEP for {n_reverse} Reverse objects → {os.path.basename(out)}")

    # Unit-aware scale: a mm-scale scene exports 1 BU = 1 mm, the default metric
    # scene (1 BU = 1 m) exports 1 BU = 1000 mm, and an explicit manual scale
    # keeps the legacy pass-through meaning.
    import re as _re

    def _max_cyl_radius(path):
        with open(path) as f:
            radii = [float(m.group(1)) for m in
                     _re.finditer(r"CYLINDRICAL_SURFACE\('',#\d+,([\d.Ee+-]+)\)", f.read())]
        if not radii:
            fail(f"no CYLINDRICAL_SURFACE in {os.path.basename(path)}")
        return max(radii)

    us = bpy.context.scene.unit_settings
    out_units = os.path.join(os.path.dirname(__file__), "smoke_units.step")
    us.scale_length = 0.001                       # mm-scale scene
    if bpy.ops.reverse.export_step(filepath=out_units, unit="MM") != {"FINISHED"}:
        fail("unit-scale STEP export failed (mm scene)")
    r_mm = _max_cyl_radius(out_units)
    if abs(r_mm - 2.0) > 1e-3:
        fail(f"mm scene: expected the r=2 BU cylinder as 2 mm, got {r_mm}")
    us.scale_length = 1.0                         # default metric scene: 1 BU = 1 m
    if bpy.ops.reverse.export_step(filepath=out_units, unit="MM") != {"FINISHED"}:
        fail("unit-scale STEP export failed (metric scene)")
    r_m = _max_cyl_radius(out_units)
    if abs(r_m - 2000.0) > 1.0:
        fail(f"metric scene: expected radius 2000 mm, got {r_m}")
    if bpy.ops.reverse.export_step(filepath=out_units, unit="MM",
                                   scale=1.0) != {"FINISHED"}:
        fail("manual-scale STEP export failed")
    r_manual = _max_cyl_radius(out_units)
    if abs(r_manual - 2.0) > 1e-3:
        fail(f"manual scale=1: expected pass-through radius 2, got {r_manual}")
    print("[ok] unit-aware export scale (scene mm / scene m / manual)")

    # A scene with no unit system has no physical scale, so the exporter can only
    # assume 1 BU = 1 output unit. That assumption is invisible in the file, so
    # it has to be stated in the report.
    us.system = "NONE"
    if bpy.ops.reverse.export_step(filepath=out_units, unit="MM") != {"FINISHED"}:
        fail("unitless-scene export failed")
    if "unit system is 'none'" not in bpy.context.scene.reverse.last_report.lower():
        fail(f"unitless scene not flagged: {bpy.context.scene.reverse.last_report!r}")
    if abs(_max_cyl_radius(out_units) - 2.0) > 1e-3:
        fail("unitless scene should pass coordinates through unchanged")
    # A manual scale is a deliberate choice, so it must NOT raise the warning.
    if bpy.ops.reverse.export_step(filepath=out_units, unit="MM", scale_mode="MANUAL",
                                   scale=10.0) != {"FINISHED"}:
        fail("manual-scale export in a unitless scene failed")
    if "unit system is 'none'" in bpy.context.scene.reverse.last_report.lower():
        fail("manual scale should not warn about the scene unit system")
    us.system = "METRIC"
    print("[ok] unitless scene flagged in the report; manual scale exempt")

    # Per-feature status outlives the toast: a cutter the pure-Python writer
    # could not cut has to stay visible on the feature after the export.
    from reverse_mesh.operators import EXPORT_STATUS_PREFIX
    feats_all = bpy.context.scene.reverse.features
    cutters = [f for f in feats_all if f.operation == "SUBTRACT"]
    if not cutters:
        cutters = [feats_all[0]]
        cutters[0].operation = "SUBTRACT"
        cut_obj = bpy.data.objects.get(cutters[0].object_name)
        if cut_obj is not None:
            cut_obj["reverse"]["op"] = "SUBTRACT"
    out_st = os.path.join(os.path.dirname(__file__), "smoke_status.step")
    if bpy.ops.reverse.export_step(filepath=out_st, unit="MM", backend="PUREPYTHON",
                                   py_cutters="MARK") != {"FINISHED"}:
        fail("pure-Python export for the status check failed")
    flagged = [f for f in bpy.context.scene.reverse.features
               if f.status.startswith(EXPORT_STATUS_PREFIX)]
    if not flagged:
        fail("pure-Python export did not flag any uncut cutter on its feature")
    if "not cut" not in flagged[0].status:
        fail(f"cutter status does not say it was not cut: {flagged[0].status!r}")
    # A clean export clears the previous export's statuses.
    for f in bpy.context.scene.reverse.features:
        if f.operation == "SUBTRACT":
            f.operation = "ADD"
            o = bpy.data.objects.get(f.object_name)
            if o is not None and "reverse" in o:
                o["reverse"]["op"] = "ADD"
    if bpy.ops.reverse.export_step(filepath=out_st, unit="MM",
                                   backend="PUREPYTHON") != {"FINISHED"}:
        fail("second pure-Python export failed")
    if any(f.status.startswith(EXPORT_STATUS_PREFIX)
           for f in bpy.context.scene.reverse.features):
        fail("export statuses were not cleared when the problem went away")
    print("[ok] uncut cutters flagged on their feature; cleared on a clean export")

    # Fail-loud export: a *runtime* OCCT failure must never fall through to the
    # pure-Python writer, which cannot cut — that would hand back a plausible
    # file with its holes filled in.
    from reverse_mesh import occ_export as _occ
    from reverse_mesh.operators import PY_FALLBACK_HINT
    _real_export, _real_avail = _occ.export, _occ.is_available
    out_fail = os.path.join(os.path.dirname(__file__), "smoke_occt_fail.step")
    if os.path.exists(out_fail):
        os.remove(out_fail)

    def _boom(*a, **kw):
        raise RuntimeError("synthetic kernel failure")

    _occ.export, _occ.is_available = _boom, (lambda: True)
    try:
        expect_refused(
            lambda: bpy.ops.reverse.export_step(filepath=out_fail, unit="MM",
                                                backend="OCCT"),
            "OCCT runtime failure")
    finally:
        _occ.export, _occ.is_available = _real_export, _real_avail
    if os.path.exists(out_fail):
        fail("OCCT runtime failure left a file behind — must write nothing")
    rep = bpy.context.scene.reverse.last_report
    if "synthetic kernel failure" not in rep or PY_FALLBACK_HINT not in rep:
        fail(f"failed-export report lacks the error or recovery hint: {rep!r}")
    if "Traceback" not in rep:
        fail("failed-export report lacks the traceback")
    print("[ok] OCCT runtime failure → CANCELLED, no file, error+hint in report")

    # Backend explicitly OCCT while it is not installed: refuse up front rather
    # than quietly downgrading to the writer that cannot cut.
    if not _occ.is_available():
        out_no_occt = os.path.join(os.path.dirname(__file__), "smoke_no_occt.step")
        if os.path.exists(out_no_occt):
            os.remove(out_no_occt)
        expect_refused(
            lambda: bpy.ops.reverse.export_step(filepath=out_no_occt, unit="MM",
                                                backend="OCCT"),
            "backend=OCCT without the kernel")
        if os.path.exists(out_no_occt):
            fail("backend=OCCT without OCCT wrote a file anyway")
        if "not installed" not in bpy.context.scene.reverse.last_report:
            fail("missing-OCCT report does not explain the refusal")
        print("[ok] backend=OCCT without the kernel → CANCELLED, no file")

        # Offline installer: a missing wheel folder must refuse before touching
        # pip; an empty one must surface pip's failure, not half-install.
        expect_refused(
            lambda: bpy.ops.reverse.install_occt(
                offline=True, directory=os.path.join(os.path.dirname(__file__),
                                                     "no_such_wheels_dir")),
            "offline OCCT install with a missing folder")
        empty_dir = os.path.join(os.path.dirname(__file__), "smoke_empty_wheels")
        os.makedirs(empty_dir, exist_ok=True)
        try:
            expect_refused(
                lambda: bpy.ops.reverse.install_occt(offline=True,
                                                     directory=empty_dir),
                "offline OCCT install from an empty folder")
        finally:
            os.rmdir(empty_dir)
        if _occ.is_available():
            fail("failed offline installs must not leave OCCT importable")
        print("[ok] offline OCCT install refuses missing/empty wheel folders")

    # An unwritable destination is an ERROR toast, not a raw traceback.
    bad_path = os.path.join(os.path.dirname(__file__), "no_such_dir_xyz", "x.step")
    expect_refused(
        lambda: bpy.ops.reverse.export_step(filepath=bad_path, unit="MM",
                                            backend="PUREPYTHON"),
        "export to an unwritable path")
    if "Could not write" not in bpy.context.scene.reverse.last_report:
        fail("unwritable-path report does not name the write failure")
    print("[ok] unwritable export path → clean CANCELLED")

    # Whole-mesh auto-decompose (global-optimization path). A subdivided cube must
    # come back as 6 planes in a SEPARATE 'Reverse Auto' collection, tagged AUTO,
    # exportable on its own. (Called as execute() — modal doesn't pump headless.)
    from reverse_mesh.operators import AUTO_COLLECTION
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0.0, 60.0, 0.0))
    dcube = bpy.context.active_object
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.subdivide(number_cuts=3)          # 16 quads per side
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.objects.active = dcube
    settings.decompose_tolerance = 0.02
    settings.decompose_min_faces = 4
    if bpy.ops.reverse.auto_decompose() != {"FINISHED"}:
        fail("auto_decompose failed")
    coll = bpy.data.collections.get(AUTO_COLLECTION)
    if coll is None or len(coll.objects) < 6:
        fail(f"auto-decompose collection missing/short: {coll and len(coll.objects)}")
    auto_objs = list(coll.objects)
    if any(o["reverse"]["group"] != "AUTO" for o in auto_objs):
        fail("an auto object is missing its AUTO group tag")
    auto_feats = [f for f in bpy.context.scene.reverse.features if f.group == "AUTO"]
    kinds = sorted(f.kind for f in auto_feats)
    print(f"[ok] auto-decompose → {len(auto_feats)} AUTO features in "
          f"'{AUTO_COLLECTION}': {kinds}")
    if kinds != ["PLANE"] * 6:
        fail(f"expected 6 planes from a cube, got {kinds}")

    # Export just the AUTO set.
    out_auto = os.path.join(os.path.dirname(__file__), "smoke_auto.step")
    if bpy.ops.reverse.export_step(filepath=out_auto, unit="MM",
                                   group_filter="AUTO") != {"FINISHED"}:
        fail("AUTO-only STEP export failed")
    if not os.path.exists(out_auto) or os.path.getsize(out_auto) < 500:
        fail("AUTO STEP file missing or too small")
    print("[ok] exported AUTO-only STEP")

    # Leftover capture: a cube with a heavily-noised top face decomposes into the
    # clean sides plus a 'Reverse_Leftover' MESH_PATCH that exports as faceted
    # faces. (Re-runs auto-decompose with keep-leftovers on.)
    import random as _random
    bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0.0, 90.0, 0.0))
    lcube = bpy.context.active_object
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.subdivide(number_cuts=3)
    bpy.ops.object.mode_set(mode="OBJECT")
    rnd = _random.Random(7)
    for v in lcube.data.vertices:                  # noise only the top's interior
        if v.co.z > 0.99 and abs(v.co.x) < 0.9 and abs(v.co.y) < 0.9:
            v.co.z += rnd.uniform(-0.4, 0.4)
    bpy.context.view_layer.objects.active = lcube
    settings.decompose_keep_leftovers = True
    if bpy.ops.reverse.auto_decompose() != {"FINISHED"}:
        fail("auto_decompose (leftovers) failed")
    settings.decompose_keep_leftovers = False
    lo_obj = next((o for o in bpy.data.collections[AUTO_COLLECTION].objects
                   if o.name.startswith("Reverse_Leftover")), None)
    if lo_obj is None:
        fail("no Reverse_Leftover object was created for the noisy faces")
    if lo_obj["reverse"]["kind"] != "MESH_PATCH" or lo_obj["reverse"]["group"] != "AUTO":
        fail(f"leftover object tagged wrong: {dict(lo_obj['reverse'])}")
    if len(lo_obj.data.polygons) == 0:
        fail("leftover object has no faces")
    if not any(f.kind == "MESH_PATCH" for f in bpy.context.scene.reverse.features):
        fail("no MESH_PATCH feature in the stack")
    out_lo = os.path.join(os.path.dirname(__file__), "smoke_leftover.step")
    if bpy.ops.reverse.export_step(filepath=out_lo, unit="MM", group_filter="AUTO",
                                   backend="PUREPYTHON") != {"FINISHED"}:
        fail("leftover STEP export failed")
    with open(out_lo) as f:
        lo_text = f.read()
    if "SHELL_BASED_SURFACE_MODEL(" not in lo_text or "'leftover'" not in lo_text:
        fail("exported STEP is missing the faceted leftover patch")
    print(f"[ok] leftover capture: {len(lo_obj.data.polygons)} faces → "
          f"'{lo_obj.name}' → faceted faces in STEP")

    # Clear Auto Set removes the collection's objects and the AUTO features.
    if bpy.ops.reverse.clear_auto_set() != {"FINISHED"}:
        fail("clear_auto_set failed")
    coll = bpy.data.collections.get(AUTO_COLLECTION)
    if coll is not None and len(coll.objects) != 0:
        fail("clear_auto_set left objects behind")
    if any(f.group == "AUTO" for f in bpy.context.scene.reverse.features):
        fail("clear_auto_set left AUTO features behind")
    print("[ok] clear auto set removed objects + features")

    # Volumetric SOLID decompose: a capsule (sphere stretched into a pill) must
    # come back as cylinder + 2 spheres in the 'Reverse Solid' collection, tagged
    # BOOL, regardless of tessellation — the volume/boolean path.
    from reverse_mesh.operators import SOLID_COLLECTION
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=32, radius=1.0,
                                         location=(0.0, -60.0, 0.0))
    cap = bpy.context.active_object
    bpy.ops.object.mode_set(mode="EDIT")
    cbm = bmesh.from_edit_mesh(cap.data)
    for v in cbm.verts:
        if v.co.z > 0.05:
            v.co.z += 1.5
        elif v.co.z < -0.05:
            v.co.z -= 1.5
    bmesh.update_edit_mesh(cap.data)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.objects.active = cap
    settings.solid_resolution = 36
    if bpy.ops.reverse.solid_decompose() != {"FINISHED"}:
        fail("solid_decompose failed")
    bfeats = [f for f in bpy.context.scene.reverse.features if f.group == "BOOL"]
    bkinds = sorted(f.kind for f in bfeats)
    print(f"[ok] solid decompose → {len(bfeats)} BOOL prims: {bkinds}")
    if bkinds != ["CYLINDER", "SPHERE", "SPHERE"]:
        fail(f"capsule should be cylinder + 2 spheres, got {bkinds}")
    scoll = bpy.data.collections.get(SOLID_COLLECTION)
    if scoll is None or len(scoll.objects) != 3:
        fail(f"'{SOLID_COLLECTION}' should hold 3 solids")
    out_solid = os.path.join(os.path.dirname(__file__), "smoke_solid.step")
    if bpy.ops.reverse.export_step(filepath=out_solid, unit="MM",
                                   group_filter="BOOL") != {"FINISHED"}:
        fail("BOOL-only STEP export failed")
    if not os.path.exists(out_solid) or os.path.getsize(out_solid) < 500:
        fail("BOOL STEP file missing or too small")
    if bpy.ops.reverse.clear_solid_set() != {"FINISHED"}:
        fail("clear_solid_set failed")
    if any(f.group == "BOOL" for f in bpy.context.scene.reverse.features):
        fail("clear_solid_set left BOOL features behind")
    print("[ok] solid set exported (BOOL filter) and cleared")

    # Select Non-Manifold (Part Inspector remediation): an open mesh — a lone
    # plane has 4 boundary edges — must land in Edit Mode with exactly those
    # edges selected; a closed cube must refuse and leave the mode untouched.
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.mesh.primitive_plane_add(location=(0.0, -70.0, 0.0))
    plane = bpy.context.active_object
    if bpy.ops.reverse.select_non_manifold() != {"FINISHED"}:
        fail("select_non_manifold refused an open mesh")
    if plane.mode != "EDIT":
        fail("select_non_manifold should end in Edit Mode for repair")
    pbm = bmesh.from_edit_mesh(plane.data)
    n_sel = sum(1 for e in pbm.edges if e.select)
    if n_sel != 4:
        fail(f"expected the plane's 4 boundary edges selected, got {n_sel}")
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.mesh.primitive_cube_add(location=(0.0, -75.0, 0.0))
    closed = bpy.context.active_object
    if bpy.ops.reverse.select_non_manifold() != {"CANCELLED"}:
        fail("select_non_manifold should refuse a manifold mesh")
    if closed.mode != "OBJECT":
        fail("refusing on a manifold mesh must not change the mode")
    print("[ok] select non-manifold: open plane → 4 edges in Edit Mode; cube refused")

    # Overlay manager (INFRA-B): enable/disable must be leak-free — exactly one
    # draw handler while active, none after clearing.
    from reverse_mesh import overlay
    tri = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    col = [(1, 0, 0, 1)] * 3
    overlay.set_tris("smoke:tris", tri, col)
    overlay.set_lines("smoke:lines", [(0, 0, 0), (1, 1, 1)], [(0, 1, 0, 1)] * 2)
    if sorted(overlay.active_keys()) != ["smoke:lines", "smoke:tris"]:
        fail(f"overlay keys wrong: {overlay.active_keys()}")
    if overlay._handle is None:
        fail("draw handler not installed while overlays active")
    overlay.clear("smoke:tris")
    if overlay.active_keys() != ["smoke:lines"]:
        fail("overlay clear(key) did not remove just one")
    overlay.clear_all()
    if overlay.active_keys() or overlay._handle is not None:
        fail("overlay clear_all left state behind (handler leak)")
    print("[ok] overlay manager enable/clear leak-free")

    reverse_mesh.unregister()
    print("[ok] unregistered")
    print("\nALL BLENDER SMOKE CHECKS PASSED")


if __name__ == "__main__":
    main()
