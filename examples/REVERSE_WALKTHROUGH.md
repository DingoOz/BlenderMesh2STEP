# Worked example: reverse-engineering a scanned bracket

The [coupling example](COUPLING_WALKTHROUGH.md) builds a part *forward* from
known features. This one goes the other way — the direction the add-on is named
for: you start with a **triangulated, noisy, damaged mesh** (as if it came off a
3D scanner) and end with a **watertight AP242 STEP solid** carrying exact,
manufacturable dimensions.

Every step below is *verified*: the generator script replays the whole
walkthrough headless and fails if any claim stops being true.

```
blender --background --python examples/build_scan_bracket.py
```

That writes `examples/scan_bracket.blend` — open it and follow along.

## The part, and what's wrong with it

A steel L-bracket: a 60 × 40 × 8 mm base with a 60 × 8 × 32 mm upright
(34 560 mm³). The "scan" is triangulated at ~3 mm resolution with ±0.02 mm
vertex noise, and carries two defects you will meet on real scans:

* **a hole** — a patch of missing triangles on the underside (occlusion,
  a failed registration, tape on the part…);
* **a blob** — a raised freeform lump on the base (weld splatter, putty,
  or simply scan garbage). It is *not* part geometry.

## Step 1 — Part Inspector: know what you have

`N` panel → **Reverse** tab → **Part Inspector** → **Part Stats (active mesh)**.

```
Watertight: NO — 11 open/non-manifold edge(s)
Volume: ~35550 mm³ (unreliable — not closed)
```

The volume is flagged unreliable because the mesh is open. Don't skip this —
every downstream step (fitting, decomposition, watertight export) degrades on
an open mesh, and the tools will keep telling you so until it's fixed.

## Step 2 — Select Non-Manifold → repair

Still in the Part Inspector, press **Select Non-Manifold** (it turns red when
the last stats found open edges). You land in Edit Mode with exactly the
problem edges selected — here, the rim of the missing patch.

Repair: `Mesh → Clean Up → Fill Holes` (or `F` over a simple hole), then
re-run **Part Stats**:

```
Watertight: YES (closed manifold)
Volume: 35550 mm³
```

Watertight — but ~990 mm³ over the true part. That's the blob, which is still
on the mesh. Numbers first, trust later.

## Step 3 — Fit everything, read the honest summary

Enter Edit Mode, select all faces (`A`). In the **Reverse** panel set primitive
to **Auto**, enable **Segment regions**, and press **Fit**. The toast reports
exactly what happened:

```
Fitted 24 regions: 4× cylinder, 15× plane, 5× sphere
```

The bracket's **8 flat faces come back as 8 large planes**. The other 16
"features" are small fragments — the fitter tiling the blob and the filled
patch with whatever locally fits. That is what scan noise looks like through
an honest fitter: it never hides a region, it fits what it can and counts
everything. Fragments are easy to spot in the feature list (tiny extents) —
they are yours to delete, not the tool's to silently absorb.

## Step 4 — The blob: a bad fit that stays flagged

Select just the blob's faces (click one, then **Select Similar**, or box-select
it), switch **Segment regions** off, and press **Fit**:

```
Sphere · r=11.83  ·  RMS 1.093 (3.57%)
```

The best primitive is a sphere at **3.57% deviation — nearly twice the 2%
tolerance**. The toast warns, and — new in this release — the feature itself
keeps a red status in the list until you re-fit or delete it:

> Fit deviates 3.57% of the region size (tolerance 2.00%) — check the
> selection or re-fit

A toast disappears; the status doesn't. Nothing out-of-tolerance rides into
your STEP unnoticed. The right call here: the blob is not part geometry —
delete the feature (and optionally the blob from the mesh).

## Step 5 — The fitted planes ARE your measurements

Click a large plane feature and open **Edit Params**: the fitted `point` /
`normal` are the measured face position. Averaged over hundreds of noisy
vertices, the fits recover the true geometry far below the noise floor:

```
x planes at 0.00, 60.00
y planes at 0.00, 8.00, 40.00
z planes at 0.00, 8.00, 40.00
```

All 8 faces to better than 0.15 mm — from a ±0.02 mm-noise scan, without
dimension snapping. (Enable **Snap dimensions** to round near-nice values on
parts where you know the design intent.)

## Step 6 — Rebuild from measurements, export one solid

Delete the fit patches (Clear), then in **Build → STEP Primitives** add two
**Box** features with the measured dimensions, role **Add**:

| Slab | Center | Size |
|------|--------|------|
| Base | (30, 20, 4) | 60 × 40 × 8 |
| Upright | (30, 4, 24) | 60 × 8 × 32 |

**Fitted Features → Export STEP (AP242)**: backend **OCCT**, **Merge into one
solid** ON, feature set **Built only**. The Validation Report shows one
watertight solid, and the volume is the measured 34 560 mm³ — the blob's
990 mm³ of garbage is gone because *you* decided it wasn't part geometry.

No OCCT kernel installed? The export now **refuses** rather than writing a
file with un-cut geometry — install it from the Reverse panel (one click) or
explicitly choose the pure-Python backend for a reference-only file.

## Why this workflow is shaped like this

A scanner gives you coordinates; it doesn't give you intent. The add-on's job
splits cleanly in two:

* **It measures.** Fits are least-squares over every selected vertex, so
  dimensions come back *below* the noise floor — and anything that fits worse
  than tolerance says so, on the toast, on the feature, and in the report.
* **You decide.** Which regions are real features, which are artefacts, what
  the design dimensions were. The blob is one click to delete once the tool
  has told you — loudly — that it isn't any primitive.

The result is a STEP a machine shop can quote from: not a tessellated
approximation of a noisy scan, but the part the scan was *of*.
