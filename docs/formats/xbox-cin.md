# Xbox cinematics (`.cin`, package entry type 5)

Parser: [`formats/xbox_cin.py`](../../crimson_skies_importer/formats/xbox_cin.py). Scenes are built by
[`xbox_cinematics.py`](../../crimson_skies_importer/xbox_cinematics.py). The layout was reverse-engineered from the disc and from the
player in the game's `default.xbe`. All 3,025 entries on the disc (2,200 distinct files) parse to their
last byte.

A cinematic is a set of [`.anm` animations](xbox-anm.md) that play together, one per unit or camera. The
cuts between cameras, the sounds and the effects are the animations' [commands](#commands).

| Files | Distinct | What they are |
|---|---|---|
| `Nathan_Land_…`, `Nathan_TakeOff_…`, `Nathan_Mount_…`, `Nathan_DisMount_…` | 2,020 | Landing, taking off and using guns, one per aircraft and place |
| `default_…` | 33 | Stunts and stalls: the aircraft and its chase camera |
| `default1.cin` | 31 | Empty: 33 bytes, no slots. They differ only in leftover memory |
| The others | 116 | Story scenes of one level |

## Layout

```
u8             storage        0 = keys in the tracks, 1 = keys in a frame block
u32            frame count
u32            slot count
slot[count]
frame block                   (storage 1 only)
```

### Slot

```
lstr           index          "0", "1", "2", …
animation                     a complete .anm, from its first byte to its last command
```

The animation is laid out as in [xbox-anm.md](xbox-anm.md#layout), with two differences:

- Its first byte repeats the cinematic's storage value, so it is 1 in most cinematics.
- With storage 1 every track has a key count of 0. The keys are in the frame block.

Its frame count is the cinematic's. Its **name says what it drives**: see [Targets](#targets).

### Frame block

Used by all but the 33 `default_…` stunts, which have storage 0. The game streams it, a frame at a time. Offsets are relative
to the start of the block.

| Offset | Type | Field |
|---|---|---|
| 0 | u32 | Frame count `f` |
| 4 | u32 | Slot count `s` |
| 8 | u32 | Base address: where the block was in memory when it was written |
| 12 | u32 | Size of the largest frame |
| 16 | u32[f + 1] | Address of each frame, then of the end. Subtract the base address to get an offset |
| 20 + 4f | u32[s] | Track count of each slot |
| 20 + 4f + 4s | | Frames |

The last address is the end of the file. A cinematic without slots has a block of 24 bytes, which hold
nothing.

A frame holds one record per track: slot after slot, and in each slot in the order of its tracks.

```
u8             mask           which of the fields follow
f32[3]         position       mask & 1
f32[3]         scale          mask & 2
f32[3]         shear          mask & 4
f32[4]         rotation       mask & 8     quaternion x, y, z, w
```

A field that is left out **keeps its value from the frame before**. Frame 0 has them all. So the frames
have to be read in order:

```python
now = zeros(tracks, 13)                       # position 0:3, scale 3:6, shear 6:9, rotation 9:13
for f in range(frames):
    at = block + address[f] - base
    for t in range(tracks):
        mask = data[at]; at += 1
        for bit, first, n in ((1, 0, 3), (2, 3, 3), (4, 6, 3), (8, 9, 4)):
            if mask & bit:
                now[t, first:first + n] = floats(data, at, n); at += 4 * n
    keys[f] = now
```

## Time

**15 frames a second**, the same as every `.anm`: the game has one animation clock. Players of the game
confirm the speed, and the soundtracks agree with it. Over 92 story scenes, the frames divided by the
length of the scene's sound have a median of 14.5 a second, with most sounds running on a little past
the picture.

## Targets

The keys are local transforms in the model's Direct3D frame, as in an `.anm`. A `Model_Root` track places
the whole unit.

| Slot name | Drives |
|---|---|
| A unit of the level (`Zep_Pandora`, `Cin_Engine`) | That unit |
| `player0`, `player1`, … | The player's aircraft |
| `relative` | Nothing. It has no tracks and marks a cinematic that is played relative to a unit |
| Any, with a track `camera1`, `camera2`, … | That camera. The slot is called `camera1` or `Camera1_Group` |

- **Unit names are not case-sensitive**, and not every unit is in the level package. The story scenes have
  511 slots that are not cameras. 308 name a placed unit, 19 a model that the package has without a
  placement (`Char_Nathan`, `Zep_Pandora`), 43 a player's aircraft, and 6 are `relative`. The other 135
  name units that the mission spawns and effects.
- **`Airplane`**, in the stunts, is the aircraft that flies the stunt.

### World and relative space

Without a `relative` slot, `Model_Root` and camera keys are in world space. That is so for 110 of the
116 story scenes.

With one, they are in the space of a unit that the game picks when it starts the cinematic: the landing
strip, the gun, the Pandora's dock. The game multiplies them by that unit's world matrix. The file does
not name the unit. The console command is `cinematic <path> [relative unit]`.

### Cameras

A camera's track has a position and a rotation. It looks along its local **+Z**, with +Y up.

There is no lens data. The field of view is a constant 60°, measured **vertically** (`NormalViewFov` in
`default.xbe`, which nothing on the disc overrides).

A cinematic starts on camera 1. The command `setcam` cuts to another one.

## Commands

The commands are at the end of each animation, mostly the one of `camera1`, as a frame and a string.
Frame −1 (`0xFFFFFFFF`) means before the first frame. Case varies, and `;` separates several commands in
one string.

| Command | Effect |
|---|---|
| `setcam 2` | Cut to `camera2`. Sometimes written `Setcam1` |
| `sound X.wav`, `dlg X.wav`, `musiclist X` | Sound effect, dialogue, music |
| `<unit>.show`, `<unit>.hide [seconds]` | Show or hide a unit |
| `<unit>.showpart <node>`, `<unit>.hidepart <node>` | Show or hide one node, such as `landing_gear` or `pilot1` |
| `<unit>.effect <name>`, `.stopeffects`, `.starteffects` | Particle effects at the unit |
| `<unit>.anim <file> [loop]`, `anim <file> [loop]` | Start an `.anm` or another `.cin` |
| `cinematic <file>` | Start another cinematic |
| `shakecamera <type>` | `SmImpact`, `MdImpact`, `LgImpact`, `boost` |
| `fadeout <seconds> <r> <g> <b>` | Fade to a colour |
| `<unit>.boost on`, `.fire`, `.damage`, `.minhealth`, `.delete` | Game logic |

A command can lie after the last frame: `default_stall` has 25 frames and a command at frame 50.

## Conversion to Blender

Positions, scales, rotations and frames convert [as in an `.anm`](xbox-anm.md#conversion-to-blender).
Two things are particular to cinematics:

- A Blender camera looks along its local −Z. After the usual conversion it has to be turned by +90°
  about its own X axis.
- The lens is `sensor_fit = 'VERTICAL'` with `angle_y = 60°`.

### What the importer does with a level's cinematics

With the *Cinematics* option on, a level's story scenes are laid out **one after another on the timeline**,
in the order of their names.

- Each scene is one action, with a slot for every unit and camera, placed as NLA strips in a track named
  `Cinematics`. The strips end with the scene. Below them, a `Rest` strip holds what the unit is like
  without the scenes, and a `Level` strip its own `.anm`, so between and after the scenes the level is
  unchanged.
- Every cut is a timeline marker bound to a camera.
- `show`, `hide`, `delete`, `showpart` and `hidepart` are applied. The other commands are listed, with their
  frame and time, in a text named after the file.
- Models that the package has without a placement are added and shown only in their scenes. For `player0` the
  Devastator (`PF_Devastator.bin`) stands in, if the source has it. Units that are nowhere in the package
  become empties that move as the unit would.
- 103 of the 116 story scenes are imported. Eight have no camera: they are long movements that the game runs
  during play (`Holly_Start`, `SH_Boss_CrabWalk`). Five are relative to a unit that the file doesn't
  name. The sixth relative one, `AX_Scout01_Outhouse`, moves the outhouse itself, which gives the place.
