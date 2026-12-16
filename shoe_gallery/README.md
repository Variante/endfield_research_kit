# Sole Archive

Run `python shoe_gallery/gallery.py` from the repository root and open
[the local gallery](http://127.0.0.1:8774/). The server listens on loopback only.
The gallery runs independently of the main WebUI and Unity editor.

Search for an operator, choose a side or the pair, and drag to turn the model.
Scroll or pinch to zoom. Right-drag or use two fingers to pan. Choose Inside
to see the collar and footbed, or Sole to inspect the tread. The URL fragment
links to an operator, for example [Kay](http://127.0.0.1:8774/#sweetpie).

[Si](http://127.0.0.1:8774/#jsspsi) also has a Section view. Select a single
boot and rotate the cutaway to see the full footbed. The cut is a viewing
plane, so the exposed cross section has no cap.

## First build

Use a separate Python 3.12 environment for this project. The mesh builder
uses NumPy and SciPy for geometry and Pillow for PNG conversion. The browser
uses WebGL 2 and a locally installed copy of Three.js.

```powershell
Set-Location shoe_gallery
npm ci
python -m pip install "numpy>=2.1" scipy Pillow
python build.py
python gallery.py
```

The builder reads the existing `export_full/game/Table/CharacterTable.json`,
`export_full/game/Unity/Mesh` and `export_full/game/Unity/Texture2D`.
After a full build, `python build.py sweetpie wolfgd` rebuilds just those
entries. Keep generated models, portraits and atlases in the ignored
`shoe_gallery/data/` directory. Atlas files can contain unrelated parts
of a costume. Keep the gallery local.

## Reconstruction limits

The catalog uses the base character models and skips the shared Endministrator
alias. An entry with no identified shoe is marked N/A. No costume variants
are included. The builder selects the largest matching LOD0 OBJ for each
configured cloth slot. Atlas selection and cut heights are per-model estimates.
The About dialog lists the source mesh and diffuse filenames.

For Si, `si.py` separates the upper along the exported sole UV seam and
insets a second surface from the tongue to the toe. The binding follows
both side slits. The heel cup, footbed pitch, suede and stitching are
reconstructed. The fitted liner uses part ID -2 with eight floats per vertex
(position, normal, brightness and material), while the generic liner uses
ID -1 with four (position and brightness).

The builder groups welded components, clips continuous garments, and preserves
the exported UVs and normals. It fits a rim, inner walls and recessed footbed
to the selected opening. Those surfaces and the woven lining shader are
synthetic. Small gaps, intersecting surfaces and garment remnants are possible.
The meshes are intended for inspection and have no watertightness guarantee.

The WebGL shader adapts packed normal decoding and cloth material channels from
`endfield_reconstruction_lab/Assets/EndfieldGraphShaderLab/Shaders/EndfieldCharacterNPRGameLike.shader`.
It derives tangents from UVs, uses studio lighting and limits maps to 2048 pixels.
Unity's native render passes, dynamic shadows, post-processing and frame parity
are outside this implementation.

