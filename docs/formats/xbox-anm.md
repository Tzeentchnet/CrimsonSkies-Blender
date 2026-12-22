# Xbox animations (`.anm`, package entry type 4)

Parser: [`formats/xbox_anim.py`](../../crimson_skies_importer/formats/xbox_anim.py). All 674
animations on the disc parse.

The format is the compiled form of the `AnimationSet` / `AnimationKeyNew` templates from the
authoring `.x` files that the game embeds. Each track holds sampled local transforms for one
named node.

## Layout

```
u8             0              (any other value is rejected; 1 is used inside cinematics)
u32            frame count
lstr           animation name
u32            track count
track[count]
u32            command count
command[count]
```

### Track

```
lstr           target node name
u32            key count
key[count]     56 bytes each
```

### Key (56 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | i32 | Frame number. The first can be −1: the pose just before the start |
| 4 | f32[3] | Position |
| 16 | f32[3] | Scale |
| 28 | f32[3] | Shear |
| 40 | f32[4] | Rotation quaternion `x, y, z, w` |

The keys are the node's **local** transform, in the model's Direct3D frame. The rate is 15
frames per second: the animation clock in `default.xbe` multiplies the time by 15, and players of the game
confirm the speed. The game interpolates between keys.

### Command

```
u32            frame
lstr           command string
```

Commands are events fired at a frame (sounds, effects, script hooks). The importer reads them
but does not apply them.

## Conversion to Blender

| Channel | Conversion |
|---|---|
| Position | `(x, y, z) → (x, z, y)` |
| Scale | `(sx, sy, sz) → (sx, sz, sy)` |
| Rotation | D3D `(x, y, z, w)` → Blender `(w, −x, −z, −y)` |
| Shear | Dropped |
| Frame | Blender frame `= stored frame × scene rate / 15 + 1`, at 30 fps by default: every second frame |

On plain objects, every key becomes a linear keyframe. On skinned models, the track is applied
to the pose bone of the same name. Each key is converted to the bone's rest space
(`rest⁻¹ · key`), and all the tracks of one animation share a single armature action.

## Which objects an animation drives

An `.anm` names its targets only by node name, and node names repeat across models, so the
importer has to guess which model each animation is for.

- **Model imports**: each animation goes to the one imported model that shares the most node
  names with it.
- **Level imports**: a level package holds every animation its mission might play. The
  importer:
  1. ignores Maya default names (`pCube1`, `polySurface3`, `group2`, `locator1`, …) and the
     animation's own group node;
  2. gives the animation to the units that have the most of its remaining "distinctive"
     targets. It must be at least two of them, or all of them if there are fewer than two.
     Several instances of one model tie, and all of them get it;
  3. when there is no distinctive target, gives it to units that contain every target;
  4. treats a `Model_Root` track as a world placement, and gives it only to the unit whose root
     is within 0.5 units of the track's first position. Examples are `Beacon_Falling` and
     `Talon_Falling` in Final_Boss.
