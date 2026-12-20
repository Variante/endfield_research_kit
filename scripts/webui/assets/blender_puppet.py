"""Build an effect puppet (overrides/effect_puppets.json) as a Blender scene.

Blender runs this file, not ``python -m``; start it from the repository root
(the default paths are root-relative), for example:

    blender -b --python scripts/webui/assets/blender_puppet.py -- \
        --puppet dlgtl_e11m1_6_sub_1/cam43/Huajuan3 --out puppet.blend

The recipe is the one the WebUI Assets puppet panel plays. Textures are found
by stem under ``<export-root>/game/Unity/Texture2D``; the voice line comes from
the Audio page's published conversation sidecar. The scene is 30 fps with frame
1 at the recipe's timeline clip start.

Layout (1 Blender unit = canvas width, so a 1024 x 2048 canvas is 1 x 2):
  <id> root empty
    Body       plane, one material switching frame textures by the object's
               ``mouth`` property (0 rest, 1 open, 2 round, 3 glance), with the
               VFXBaseV2 disturb wobble driven by scene time
    Paper      optional plane with the scroll's blank paper panel
    Eye_<node> pivot empties at the measured eye centres, rotated by the
               decoded timeline curves; Pupil_<node> planes are their children

Mouth keys come from the voice loudness (quiet rest, mid round, loud open), the
same assumption the WebUI panel lists; the recipe's ``assumptions`` are copied
into the root's custom properties.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import bpy

FPS = 30
MOUTH_INDEX = {"rest": 0, "open": 1, "round": 2, "glance": 3}


def parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--puppet", default="dlgtl_e11m1_6_sub_1/cam43/Huajuan3")
    parser.add_argument("--recipes", type=Path, default=Path("webui/overrides/effect_puppets.json"))
    parser.add_argument("--export-root", type=Path, default=Path("export_full"))
    parser.add_argument("--webui-data", type=Path, default=Path("webui/data"))
    parser.add_argument("--out", type=Path, help="save the .blend here")
    parser.add_argument("--render", type=Path, help="also render these frames to <render>_<frame>.png")
    parser.add_argument("--frames", default="", help="comma-separated frames for --render")
    parser.add_argument("--no-paper", action="store_true")
    args = parser.parse_args(argv)
    # Blender reads relative image paths against the .blend, so pin them now.
    for name in ("recipes", "export_root", "webui_data"):
        setattr(args, name, getattr(args, name).resolve())
    return args


def find_texture(export_root: Path, stem: str) -> Path:
    folder = export_root / "game/Unity/Texture2D"
    found = sorted(folder.glob(f"{stem}_p*.png")) or sorted(folder.glob(f"{stem}.png"))
    if not found:
        raise FileNotFoundError(f"{stem} not found in {folder}")
    return found[0]


def load_image(path: Path, non_color: bool = False) -> bpy.types.Image:
    image = bpy.data.images.load(str(path), check_existing=True)
    image.alpha_mode = "STRAIGHT"
    if non_color:
        image.colorspace_settings.name = "Non-Color"
    return image


def timeline_frame(time: float, start: float) -> float:
    return 1 + (time - start) * FPS


def unit_plane(name: str, width: float, height: float) -> bpy.types.Object:
    """Plane in the XZ plane facing -Y (the default front view), origin at its centre."""
    mesh = bpy.data.meshes.new(name)
    w, h = width / 2, height / 2
    mesh.from_pydata([(-w, 0, -h), (w, 0, -h), (w, 0, h), (-w, 0, h)], [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.new(name="UVMap")
    for loop, coord in zip(uv.data, [(0, 0), (1, 0), (1, 1), (0, 1)]):
        loop.uv = coord
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def new_material(name: str) -> tuple[bpy.types.Material, bpy.types.NodeTree]:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = "BLENDED"
    elif hasattr(mat, "blend_method"):
        mat.blend_method = "BLEND"
    if hasattr(mat, "use_backface_culling"):
        mat.use_backface_culling = False
    tree = mat.node_tree
    tree.nodes.clear()
    return mat, tree


def unlit_output(tree, color_socket, alpha_socket, x: int = 900):
    """Emission mixed over transparency: the VFX materials ignore scene lighting."""
    nodes, links = tree.nodes, tree.links
    emission = nodes.new("ShaderNodeEmission")
    emission.location = (x - 200, 100)
    transparent = nodes.new("ShaderNodeBsdfTransparent")
    transparent.location = (x - 200, -60)
    mix = nodes.new("ShaderNodeMixShader")
    mix.location = (x, 0)
    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (x + 200, 0)
    links.new(color_socket, emission.inputs["Color"])
    links.new(alpha_socket, mix.inputs[0])
    links.new(transparent.outputs[0], mix.inputs[1])
    links.new(emission.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], out.inputs["Surface"])


def time_value_node(tree, location):
    """Value node driven by scene time in seconds (frame 1 = 0 s)."""
    node = tree.nodes.new("ShaderNodeValue")
    node.label = "time (s)"
    node.location = location
    fcurve = node.outputs[0].driver_add("default_value")
    fcurve.driver.expression = f"(frame - 1) / {FPS}"
    return node


def body_material(recipe: dict, images: dict) -> bpy.types.Material:
    mat, tree = new_material(f"{recipe['id']}/body")
    nodes, links = tree.nodes, tree.links
    body = recipe.get("bodyMaterial", {})

    uv = nodes.new("ShaderNodeUVMap")
    uv.location = (-1400, 0)
    # Disturb: n = noise(uv * scale + speed * t); offset = (2n - 1) * intensity.
    time = time_value_node(tree, (-1400, -250))
    speed = nodes.new("ShaderNodeCombineXYZ")
    speed.location = (-1200, -250)
    speed.inputs[0].default_value = body.get("disturbSpeed", [0, 0])[0]
    speed.inputs[1].default_value = body.get("disturbSpeed", [0, 0])[1]
    scroll = nodes.new("ShaderNodeVectorMath")
    scroll.operation = "SCALE"
    scroll.location = (-1000, -250)
    links.new(speed.outputs[0], scroll.inputs[0])
    links.new(time.outputs[0], scroll.inputs["Scale"])
    tiled = nodes.new("ShaderNodeVectorMath")
    tiled.operation = "MULTIPLY"
    tiled.location = (-1000, -80)
    scale = body.get("disturbScale", [1, 1])
    tiled.inputs[1].default_value = (scale[0], scale[1], 1)
    links.new(uv.outputs[0], tiled.inputs[0])
    disturb_uv = nodes.new("ShaderNodeVectorMath")
    disturb_uv.operation = "ADD"
    disturb_uv.location = (-800, -150)
    links.new(tiled.outputs[0], disturb_uv.inputs[0])
    links.new(scroll.outputs[0], disturb_uv.inputs[1])

    main_uv = uv.outputs[0]
    disturb_image = images.get(body.get("disturbTexture"))
    if disturb_image:
        noise = nodes.new("ShaderNodeTexImage")
        noise.image = disturb_image
        noise.extension = "REPEAT"
        noise.location = (-600, -150)
        links.new(disturb_uv.outputs[0], noise.inputs[0])
        signed = nodes.new("ShaderNodeMath")
        signed.operation = "MULTIPLY_ADD"
        signed.location = (-320, -150)
        signed.inputs[1].default_value = 2.0
        signed.inputs[2].default_value = -1.0
        links.new(noise.outputs["Color"], signed.inputs[0])
        intensity = body.get("disturbIntensity", [0, 0])
        offset = nodes.new("ShaderNodeCombineXYZ")
        offset.location = (-150, -150)
        for axis, amount in enumerate(intensity[:2]):
            scaled = nodes.new("ShaderNodeMath")
            scaled.operation = "MULTIPLY"
            scaled.inputs[1].default_value = amount
            scaled.location = (-320, -320 - axis * 140)
            links.new(signed.outputs[0], scaled.inputs[0])
            links.new(scaled.outputs[0], offset.inputs[axis])
        shifted = nodes.new("ShaderNodeVectorMath")
        shifted.operation = "ADD"
        shifted.location = (40, 0)
        links.new(uv.outputs[0], shifted.inputs[0])
        links.new(offset.outputs[0], shifted.inputs[1])
        main_uv = shifted.outputs[0]
    main_offset = body.get("mainTexOffset", [0, 0])
    with_offset = nodes.new("ShaderNodeVectorMath")
    with_offset.operation = "ADD"
    with_offset.location = (200, 0)
    with_offset.inputs[1].default_value = (main_offset[0], main_offset[1], 0)
    links.new(main_uv, with_offset.inputs[0])

    # Frame switch: the object's "mouth" property picks one texture.
    mouth = nodes.new("ShaderNodeAttribute")
    mouth.attribute_type = "OBJECT"
    mouth.attribute_name = '["mouth"]'
    mouth.location = (200, 400)
    color, alpha = None, None
    y = 300
    for key, index in MOUTH_INDEX.items():
        frame = recipe.get("frames", {}).get(key)
        image = images.get(frame and frame.get("texture"))
        if not image:
            continue
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = image
        tex.extension = "CLIP"
        tex.label = key
        tex.location = (420, y)
        y -= 300
        links.new(with_offset.outputs[0], tex.inputs[0])
        if color is None:
            color, alpha = tex.outputs["Color"], tex.outputs["Alpha"]
            continue
        pick = nodes.new("ShaderNodeMath")
        pick.operation = "COMPARE"
        pick.inputs[1].default_value = index
        pick.inputs[2].default_value = 0.5
        pick.location = (700, y + 300)
        links.new(mouth.outputs["Fac"], pick.inputs[0])
        mix_color = nodes.new("ShaderNodeMix")
        mix_color.data_type = "RGBA"
        mix_color.location = (900, y + 300)
        links.new(pick.outputs[0], mix_color.inputs["Factor"])
        links.new(color, mix_color.inputs["A"])
        links.new(tex.outputs["Color"], mix_color.inputs["B"])
        mix_alpha = nodes.new("ShaderNodeMix")
        mix_alpha.data_type = "FLOAT"
        mix_alpha.location = (900, y + 120)
        links.new(pick.outputs[0], mix_alpha.inputs["Factor"])
        links.new(alpha, mix_alpha.inputs["A"])
        links.new(tex.outputs["Alpha"], mix_alpha.inputs["B"])
        color, alpha = mix_color.outputs["Result"], mix_alpha.outputs["Result"]
    unlit_output(tree, color, alpha, x=1300)
    return mat


def image_material(name: str, image, crop=None) -> bpy.types.Material:
    mat, tree = new_material(name)
    nodes, links = tree.nodes, tree.links
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = image
    tex.extension = "CLIP"
    tex.location = (0, 0)
    if crop:
        # Pixel crop (x0, y0, x1, y1), rows counted from the top of the image.
        width, height = image.size
        uv = nodes.new("ShaderNodeUVMap")
        uv.location = (-500, 0)
        mapping = nodes.new("ShaderNodeMapping")
        mapping.location = (-300, 0)
        mapping.inputs["Location"].default_value = (crop[0] / width, 1 - crop[3] / height, 0)
        mapping.inputs["Scale"].default_value = ((crop[2] - crop[0]) / width, (crop[3] - crop[1]) / height, 1)
        links.new(uv.outputs[0], mapping.inputs["Vector"])
        links.new(mapping.outputs[0], tex.inputs[0])
    unlit_output(tree, tex.outputs["Color"], tex.outputs["Alpha"], x=400)
    return mat


def voice_mouth_keys(path: Path, offset_frame: float) -> list[tuple[float, int]]:
    """(frame, mouth index) keys from per-frame RMS of the voice line."""
    import aud  # Blender's audio module
    import numpy as np

    sound = aud.Sound(str(path))
    samples = np.asarray(sound.data())
    rate = sound.specs[0]
    mono = samples.mean(axis=1) if samples.ndim == 2 else samples
    step = max(1, round(rate / FPS))
    rms = [float(np.sqrt(np.mean(mono[i:i + step] ** 2))) for i in range(0, len(mono), step)]
    reference = sorted(rms)[int(len(rms) * 0.95)] or 1.0
    keys, current, held = [], "rest", 0
    for index, value in enumerate(rms):
        level = min(1.0, value / reference)
        wanted = "open" if level > 0.55 else "round" if level > 0.2 else "rest"
        if wanted != current and held >= 2:
            current, held = wanted, 0
            keys.append((offset_frame + index, MOUTH_INDEX[current]))
        held += 1
    keys.append((offset_frame + len(rms), MOUTH_INDEX["rest"]))
    return keys


def voice_path(recipe: dict, webui_data: Path, export_root: Path) -> Path | None:
    voice = recipe.get("voice")
    if not voice:
        return None
    sidecar = webui_data / "lang" / voice.get("language", "CN") / "audio/conv" / f"{voice['conv']}.json"
    if not sidecar.exists():
        return None
    data = json.loads(sidecar.read_text(encoding="utf-8"))
    line = next((item for item in data.get("lines", []) if item.get("id") == voice["line"]), None)
    src = str((line or {}).get("audioSrc") or "").lstrip("/")
    if not src:
        return None
    if src.startswith("export_full/"):
        src = src[len("export_full/"):]
    path = export_root / src
    return path if path.exists() else None


def build(args: argparse.Namespace) -> None:
    recipes = json.loads(args.recipes.read_text(encoding="utf-8"))["puppets"]
    recipe = next(item for item in recipes if item["id"] == args.puppet)
    scene = bpy.context.scene
    for obj in list(scene.objects):
        bpy.data.objects.remove(obj, do_unlink=True)

    stems = {frame["texture"] for frame in recipe.get("frames", {}).values()}
    stems |= {recipe.get("pupil", {}).get("texture"), recipe.get("background", {}).get("texture")}
    disturb_stem = recipe.get("bodyMaterial", {}).get("disturbTexture")
    images = {stem: load_image(find_texture(args.export_root, stem)) for stem in stems if stem}
    if disturb_stem:
        images[disturb_stem] = load_image(find_texture(args.export_root, disturb_stem), non_color=True)

    canvas_w = recipe.get("canvas", {}).get("width", 1024)
    canvas_h = recipe.get("canvas", {}).get("height", 2048)
    unit = 1.0 / canvas_w  # Blender units per canvas pixel

    def canvas_point(px: float, py: float) -> tuple[float, float, float]:
        return ((px - canvas_w / 2) * unit, 0.0, (canvas_h / 2 - py) * unit)

    root = bpy.data.objects.new(recipe["id"], None)
    scene.collection.objects.link(root)
    root.empty_display_type = "PLAIN_AXES"
    for name, node in recipe.get("nodes", {}).items():
        for key, value in node.items():
            root[f"unity {name} {key}"] = value
    root["assumptions"] = "\n".join(recipe.get("assumptions", []))

    body = unit_plane("Body", canvas_w * unit, canvas_h * unit)
    body.parent = root
    body.data.materials.append(body_material(recipe, images))
    body["mouth"] = 0

    background = recipe.get("background", {})
    paper_image = images.get(background.get("texture"))
    if paper_image and not args.no_paper:
        paper = unit_plane("Paper", canvas_w * unit, canvas_h * unit)
        paper.parent = root
        paper.location.y = 0.002  # behind the body (camera looks along +Y)
        paper.data.materials.append(image_material(f"{recipe['id']}/paper", paper_image, background.get("cropPx")))

    timeline = recipe.get("timeline", {})
    start = timeline.get("clipStart", 0.0)
    end = timeline.get("clipEnd", start + 4)
    pupil = recipe.get("pupil", {})
    pupil_image = images.get(pupil.get("texture"))
    if pupil_image:
        pupil_mat = image_material(f"{recipe['id']}/pupil", pupil_image)
        size = pupil.get("sizePx", 40) * unit
        for node, eye in pupil.get("eyes", {}).items():
            pivot = bpy.data.objects.new(f"Eye_{node}", None)
            scene.collection.objects.link(pivot)
            pivot.parent = root
            pivot.empty_display_size = 0.05
            pivot.location = canvas_point(*eye["centerPx"])
            pivot.location.y = -0.001
            dot = unit_plane(f"Pupil_{node}", size, size)
            dot.parent = pivot
            ox, oy = eye.get("restOffsetPx", [0, 0])
            dot.location = (ox * unit, 0, -oy * unit)
            dot.data.materials.append(pupil_mat)
            # Clip keys; the track holds the last key after each clip.
            # The camera looks along +Y, so a positive rotation about Y turns
            # clockwise on screen, the same sense as the WebUI panel.
            pivot.rotation_mode = "XYZ"
            for clip in timeline.get("eyeClips", []):
                for t, degrees in clip.get("curves", {}).get(node, []):
                    pivot.rotation_euler = (0, math.radians(degrees), 0)
                    pivot.keyframe_insert("rotation_euler", index=1, frame=timeline_frame(clip["start"] + t, start))
            set_interpolation(pivot, "LINEAR")

    # Mouth: voice loudness when the line is available, else a 4-frame cycle.
    voice = recipe.get("voice") or {}
    voice_start = voice.get("timelineStart", start)
    clip = voice_path(recipe, args.webui_data, args.export_root)
    keys = []
    if clip:
        try:
            keys = voice_mouth_keys(clip, timeline_frame(voice_start, start))
        except Exception as error:  # audio decode is optional; fall back to the cycle
            print(f"voice decode failed ({error}); using a fixed mouth cycle")
        scene.sequence_editor_create()
        editor = scene.sequence_editor
        strips = editor.strips if hasattr(editor, "strips") else editor.sequences
        strips.new_sound("voice", str(clip), channel=1, frame_start=round(timeline_frame(voice_start, start)))
    if not keys:
        first = timeline_frame(voice_start, start)
        frames = round(voice.get("lipSyncDuration", 3) * FPS)
        keys = [(first + i * 4, [0, 2, 1, 2][i % 4]) for i in range(frames // 4)]
        keys.append((first + frames, 0))
    body["mouth"] = 0
    body.keyframe_insert('["mouth"]', frame=1)
    for frame, value in keys:
        body["mouth"] = value
        body.keyframe_insert('["mouth"]', frame=frame)
    set_interpolation(body, "CONSTANT")

    scene.render.fps = FPS
    scene.frame_start = 1
    scene.frame_end = round(max(timeline_frame(end, start), keys[-1][0] if keys else 1))
    scene.render.film_transparent = True
    scene.render.resolution_x = 512
    scene.render.resolution_y = 1024
    scene.view_settings.view_transform = "Standard"

    camera_data = bpy.data.cameras.new("PuppetCamera")
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = canvas_h * unit
    camera = bpy.data.objects.new("PuppetCamera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = (0, -3, 0)
    camera.rotation_euler = (math.radians(90), 0, 0)
    scene.camera = camera


def set_interpolation(obj, mode: str) -> None:
    action = obj.animation_data and obj.animation_data.action
    if not action:
        return
    curves = getattr(action, "fcurves", None)
    if curves is None:  # Blender 4.4+ layered actions
        curves = [fc for layer in action.layers for strip in layer.strips
                  for bag in strip.channelbags for fc in bag.fcurves]
    for fcurve in curves:
        for point in fcurve.keyframe_points:
            point.interpolation = mode


def main() -> None:
    args = parse_args()
    build(args)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(args.out.resolve()))
    if args.render:
        scene = bpy.context.scene
        for frame in [int(value) for value in args.frames.split(",") if value.strip()]:
            scene.frame_set(frame)
            scene.render.filepath = f"{args.render}_{frame:03d}.png"
            bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
