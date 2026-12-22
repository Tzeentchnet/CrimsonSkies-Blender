# Backlog

Work that is planned but not started. What the importer leaves out today, and why, is in
[limitations.md](limitations.md).

## Xbox: option to import a level's sun and ambient light

**What:** a *Level Lights* option on the Xbox import (and in the asset browser's import options) that adds
the level's own sun and ambient light to the scene.

**Why:** terrain, buildings and props show their baked light, but aircraft, zeppelins and vehicles are lit
dynamically in the game. In Blender they stay dark until the user adds lamps, and those lamps don't match
the level.

**What is known**

- The lights are in the scene databases, `data.zip/ca/res/<level>.sdb`. All 26 level packages have one.
- 25 of the 26 name some of their lights "runtime", in several spellings: `RUNTIME_sun`, `sun_RUNTIME`,
  `AZ_sunlightRuntime`, `CH_sunlightColor_RUNTIME`, `MP_G_Main_RUNTIME`. Most have a second one called
  either `…ambient…` or `…shadow…`. `PandoraBridge` has none with such a name.
- The strings by these names look like a rotation in degrees and a colour from 0 to 1. In `AX_Boss`,
  `AZ_sunlightRuntime` is followed by `21.18 -46.32 3.32` and `0.855 0.756 0.586`, and
  `AZ_ambientRuntime` by `0.351 0.330 0.440`.
- The other lights (`GI_Key_Light`, `GI_up_Light_grp_…`, and the point and spot lights of buildings) look
  like the ones the lightmaps were baked with. They must not be added on top of the lightmap.

**To find out**

- The `.sdb` layout. It is binary, with a string table that starts at offset 60 and leaves out repeated
  strings, so a light's values can't be read reliably by looking at the text after its name. The
  records have to be decoded. `shaders.db` seems to be the same kind of file.
- Which lights the game really uses, whether the "shadow" light is the ambient one, and the order and axes
  of the rotation. The code in `default.xbe` that loads the lights should tell.
- What to do for `PandoraBridge`.

**To build**

- A parser, `formats/xbox_scene.py`, and a format page for `.sdb` files.
- A Sun lamp for the sun, and the ambient colour as the world background or an equivalent. The colours are
  display values, as in the [materials](formats/xbox-model.md#texture-layers), so they need
  converting to linear light.
- When the source is a single `.bin` without `data.zip`, import the level without lights and say so in the
  import log.

**Done when**

- With the option on, an aircraft in a level is lit as the game's formula gives it, checked by a case in
  `tests/scene_test.py`.
- Lightmapped terrain, buildings and props look the same with the option on or off.
- With the option off, the import is the same as today.
- [limitations.md](limitations.md) and the README no longer list the light as missing.
