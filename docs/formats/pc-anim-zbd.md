# PC compiled animation archives: `cam_anim.zbd`, `mis_anim.zbd`

Parser: [`formats/pc_anim.py`](../../crimson_skies_importer/formats/pc_anim.py), a port of the
container walk in CSVM's `AnimZbd.cs` (CSVM `docs/formats/anim-definitions/compiled-archives.md`).

| File | Content |
|---|---|
| `ZBD\<chapter>\cam_anim.zbd` | The chapter's animations: cutscene cameras, scripted vehicles, ejection rigs |
| `ZBD\<chapter>\<mission>\mis_anim.zbd` | One mission's extra animations, the same format |

An archive holds **animation definitions** (AnimDefs), which describe what an animation drives:
objects, lights, sounds, effects and triggers. It also holds a pool of **SI scripts**, which are
per-node keyframe tracks compiled from `.zan` files. The importer needs only the scripts. It
walks the definitions to reach the pool, and keeps their names and script lists so that it can
tell which object a script belongs to when several share a name.

## Layout

```
header                      16 bytes
base records                nBase x 132 bytes        (skipped)
anim-file records           nAnimFiles x 84 bytes    (skipped)
info block                  108 bytes
AnimDef 0                   272 bytes                (reserved placeholder, no support data)
AnimDef 1 .. def_count-1    272 bytes + support arrays + sequences, each
script headers              script_count x 28 bytes
script bodies               to the end of the file
```

The parser requires the script pool to end exactly at the end of the file.

### Header (16 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | u32 | Signature, `0x08170616` |
| 4 | u32 | Version, `53` |
| 8 | i32 | `nBase` |
| 12 | i32 | `nAnimFiles` |

### Info block (108 bytes)

| Offset | Type | Field |
|---|---|---|
| 10 | u16 | Definition count, including the placeholder |
| 16 | u32 | Script count |

## AnimDef (272 bytes, then its variable data)

| Offset | Type | Field |
|---|---|---|
| 0 | char[32] | Animation name |
| 36 | i32 | Path point count |
| 40 | char[32] | Definition name |
| 76 | char[32] | Root object name |
| 208 | u32 | Non-zero = a leading sequence is present |
| 212 | u32 | Non-zero = a trailing sequence is present |
| 216 | u8 | Count of middle sequences |
| 217 | u8 | Object count |
| 218 | u8 | Node count |
| 219 | u8 | Light count |
| 220 | u8 | Puffer (particle effect) count |
| 221 | u8 | Dynamic sound count |
| 222 | u8 | Static sound count |
| 224 | u8 | Activation prerequisite count |
| 226 | u8 | Animation reference count |
| 227 | u8 | Script id count |

The support arrays follow the record, in this order:

| Array | Element size |
|---|---|
| Path points | 36 |
| Objects | 92 |
| Nodes | 44 |
| Lights | 44 |
| Puffers | 44 |
| Dynamic sounds | 44 |
| Static sounds | 40 |
| Activation prerequisites | 48 |
| Animation references | 72 |
| **Script ids** | 4 (`u32` index into the script pool) |

The sequences come next: the leading one (if flagged), then the middle ones, then the trailing
one (if flagged). Each sequence is a 64-byte header, whose `i32` at +60 is the body size, then
that many bytes. The importer skips sequence bodies; they hold the event logic (starting
scripts, sounds, effects, triggers).

## Script pool

### Script header (28 bytes)

| Offset | Type | Field |
|---|---|---|
| 8 | u8 | Script name length |
| 9 | u8 | Target object name length |
| 12 | u32 | Non-zero = channels use cubic splines |
| 16 | i32 | Frame count |
| 20 | i32 | Byte length of the frame data |

### Script body

The bodies follow all the headers, in the same order:

```
char[name length]        script name, e.g. "..\c1\train.zan"
char[object length]      target node name, matched against gamez node names
frames                   exactly `byte length` bytes
```

Each **frame** is one segment of the track:

| Offset | Type | Field |
|---|---|---|
| 0 | u32 | Channel flags: `0x1` translate, `0x2` rotate, `0x4` scale |
| 4 | f32 | Start time (seconds) |
| 8 | f32 | End time (seconds) |
| 12 | 76 bytes per set flag | Channels in the order translate, rotate, scale |

Each **channel** is 19 `f32`:

| Index | Content |
|---|---|
| 0–3 | Base. For rotate, a quaternion `w, x, y, z`. For translate and scale, `x, y, z` and an unused fourth value |
| 4–6 | Delta (linear rate) |
| 7–10 | Cubic coefficients `c0..c3` for X |
| 11–14 | Cubic coefficients for Y |
| 15–18 | Cubic coefficients for Z |

The cubics are always stored, but they are used only when the script's spline flag is set.

### Evaluating a channel

Let `dt = t − frame.start`, the time into the segment, and let the active segment be the last
frame whose start is ≤ `t`.

| Channel | Spline script | Linear script |
|---|---|---|
| Translate / scale | `c0 + c1·dt + c2·dt² + c3·dt³` per axis | `base + delta·dt` per axis |
| Rotate | `v` = the cubic per axis | `v = delta·dt` |

Rotation is relative to the base quaternion. `v` is a rotation vector whose length `θ` is the
half-angle, and the result is

```
e = (cos θ, v̂ · sin θ)          (w, x, y, z)
q = normalise(e ⊗ base)
```

The parser substitutes identity for a degenerate base quaternion, zero for a non-finite delta,
and the `c0` term (or zero) for a non-finite cubic result. Some shipped scripts contain such
values.

## How the importer applies scripts

- A script is keyed onto the node whose name equals its target name. When several imported
  nodes share that name, the importer picks the one under the root of the AnimDef that lists
  the script.
- A target named `camera*` that matches no node becomes a new Blender camera. This happens only
  on full level imports, not when individual objects are picked from a chapter. The camera's
  field of view is not in the script, so it is fixed at 1.2 rad.
- The importer samples each script at the scene frame rate (30 fps by default), from 0 to the
  last frame's end, and stores the samples as linear keys. Channels a script does not drive
  hold the node's rest transform.
- The first action on an object is its active action. Later ones go to muted NLA tracks.
- Action names are `<AnimDef name>|<script stem>-<object>`. The action keeps the original
  script path in `cs_script` and the spline flag in `cs_spline`.
- `cam_anim.zbd` is always read for a level. `mis_anim.zbd` is added when a *Mission* folder is
  set. A `planes.zbd` import reads every chapter's `cam_anim.zbd`.
