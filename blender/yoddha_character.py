"""Build a reusable animated 3D YODDHA character in Blender.

Run with:
  blender -b --python blender/yoddha_character.py -- --identity identity.json --audio narration.wav --output artifacts/blender
This is a Blender-native rig/animation asset generator, not a replacement for the Wan2.1
story-scene renderer. The generated .blend and preview must be inspected before production use.
"""
from __future__ import annotations

import argparse
import json
import math
import wave
from pathlib import Path

import bpy
from mathutils import Vector


def clear_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for block in bpy.data.collections:
        if block.users == 0:
            bpy.data.collections.remove(block)


def make_material(name, color, roughness=0.72):
    material = bpy.data.materials.new(name)
    material.diffuse_color = (*color, 1.0)
    material.use_nodes = True
    principled = material.node_tree.nodes.get("Principled BSDF")
    principled.inputs["Base Color"].default_value = (*color, 1.0)
    principled.inputs["Roughness"].default_value = roughness
    return material


def add_sphere(name, location, scale, material, rig, bone):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=16, location=location)
    obj = bpy.context.object
    obj.name = name
    obj.scale = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.data.materials.append(material)
    group = obj.vertex_groups.new(name=bone)
    group.add(list(range(len(obj.data.vertices))), 1.0, "REPLACE")
    modifier = obj.modifiers.new("Character deformation", "ARMATURE")
    modifier.object = rig
    obj.parent = rig
    return obj


def create_rig():
    armature = bpy.data.armatures.new("YODDHA_CharacterRig")
    rig = bpy.data.objects.new("YODDHA_CharacterRig", armature)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bones = {
        "root": ((0, 0, 0.9), (0, 0, 1.1), None),
        "spine": ((0, 0, 1.0), (0, 0, 1.75), "root"),
        "head": ((0, 0, 1.7), (0, 0, 2.25), "spine"),
        "upper_arm.L": ((0.28, 0, 1.62), (0.58, 0, 1.25), "spine"),
        "upper_arm.R": ((-0.28, 0, 1.62), (-0.58, 0, 1.25), "spine"),
        "forearm.L": ((0.58, 0, 1.25), (0.62, 0, 0.92), "upper_arm.L"),
        "forearm.R": ((-0.58, 0, 1.25), (-0.62, 0, 0.92), "upper_arm.R"),
        "thigh.L": ((0.18, 0, 0.95), (0.2, 0, 0.52), "root"),
        "thigh.R": ((-0.18, 0, 0.95), (-0.2, 0, 0.52), "root"),
        "shin.L": ((0.2, 0, 0.52), (0.2, 0, 0.12), "thigh.L"),
        "shin.R": ((-0.2, 0, 0.52), (-0.2, 0, 0.12), "thigh.R"),
    }
    for name, (head, tail, parent) in bones.items():
        bone = armature.edit_bones.new(name)
        bone.head, bone.tail = head, tail
        if parent:
            bone.parent = armature.edit_bones[parent]
            bone.use_connect = False
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.select_set(False)
    return rig


def audio_envelope(audio_path, fps=24, hop=0.08):
    if not audio_path:
        return []
    values = []
    with wave.open(str(audio_path), "rb") as source:
        rate, width, channels = source.getframerate(), source.getsampwidth(), source.getnchannels()
        raw = source.readframes(source.getnframes())
    if width != 2:
        raise ValueError("Lip-sync audio must be 16-bit PCM WAV")
    import array
    samples = array.array("h")
    samples.frombytes(raw)
    if channels > 1:
        samples = array.array("h", [sum(samples[i:i + channels]) // channels
                                    for i in range(0, len(samples), channels)])
    stride = max(1, int(rate * hop))
    for start in range(0, len(samples), stride):
        chunk = samples[start:start + stride]
        rms = math.sqrt(sum(float(v) * v for v in chunk) / max(1, len(chunk))) / 32768
        values.append(min(1.0, max(0.0, (rms - 0.008) * 18)))
    return values


def animate_character(rig, mouth, duration, audio_path=None, fps=24):
    scene = bpy.context.scene
    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = max(2, int(duration * fps))
    pose = rig.pose.bones
    walk_keys = (
        (1, 0.55, -0.55, -0.35, 0.35),
        (13, -0.55, 0.55, 0.35, -0.35),
        (25, 0.55, -0.55, -0.35, 0.35),
    )
    for frame, left_leg, right_leg, left_arm, right_arm in walk_keys:
        for name, angle in (("thigh.L", left_leg), ("thigh.R", right_leg),
                            ("upper_arm.L", left_arm), ("upper_arm.R", right_arm)):
            bone = pose[name]
            bone.rotation_mode = "XYZ"
            bone.rotation_euler.x = angle
            bone.keyframe_insert(data_path="rotation_euler", frame=frame, group=name)
        for name, angle in (("shin.L", max(0, -left_leg) * 0.8),
                            ("shin.R", max(0, -right_leg) * 0.8)):
            pose[name].rotation_mode = "XYZ"
            pose[name].rotation_euler.x = angle
            pose[name].keyframe_insert(data_path="rotation_euler", frame=frame, group=name)
    if rig.animation_data and rig.animation_data.action:
        for curve in rig.animation_data.action.fcurves:
            for point in curve.keyframe_points:
                point.interpolation = "BEZIER"
            if curve.data_path == "rotation_euler":
                curve.modifiers.new("CYCLES")
    envelope = audio_envelope(audio_path)
    if envelope:
        for index, amount in enumerate(envelope):
            frame = min(scene.frame_end, 1 + round(index * 0.08 * fps))
            mouth.scale.z = 0.1 + amount * 1.8
            mouth.keyframe_insert(data_path="scale", frame=frame, group="Audio lip-sync")
    else:
        for frame, amount in ((1, 0.1), (8, 1.2), (15, 0.1), (22, 0.9), (25, 0.1)):
            mouth.scale.z = amount
            mouth.keyframe_insert(data_path="scale", frame=frame, group="Speech preview")


def build_character(identity, output_dir, audio_path=None, preview=False):
    clear_scene()
    rig = create_rig()
    fur = make_material("Character Fur", (0.34, 0.20, 0.12))
    clothing = make_material("Traditional Nepali Clothing", (0.16, 0.27, 0.48))
    dark = make_material("Eyes and Nose", (0.025, 0.018, 0.015), 0.25)
    add_sphere("Torso", (0, 0, 1.35), (0.43, 0.27, 0.58), clothing, rig, "spine")
    add_sphere("Head", (0, 0, 2.0), (0.34, 0.30, 0.38), fur, rig, "head")
    add_sphere("Left Ear", (0.22, 0, 2.30), (0.11, 0.10, 0.25), fur, rig, "head")
    add_sphere("Right Ear", (-0.22, 0, 2.30), (0.11, 0.10, 0.25), fur, rig, "head")
    add_sphere("Muzzle", (0, -0.25, 1.92), (0.19, 0.13, 0.12), fur, rig, "head")
    mouth = add_sphere("Animated Mouth", (0, -0.365, 1.81), (0.10, 0.025, 0.02), dark, rig, "head")
    for side in (-1, 1):
        add_sphere(f"Eye {side}", (side * 0.13, -0.265, 2.02), (0.045, 0.035, 0.05), dark, rig, "head")
        add_sphere(f"Arm {side}", (side * 0.43, 0, 1.45), (0.14, 0.15, 0.36), fur, rig,
                   "upper_arm.L" if side == 1 else "upper_arm.R")
        add_sphere(f"Hand {side}", (side * 0.61, 0, 1.12), (0.12, 0.12, 0.13), fur, rig,
                   "forearm.L" if side == 1 else "forearm.R")
        add_sphere(f"Leg {side}", (side * 0.19, 0, 0.70), (0.17, 0.19, 0.40), clothing, rig,
                   "thigh.L" if side == 1 else "thigh.R")
        add_sphere(f"Foot {side}", (side * 0.19, -0.08, 0.35), (0.17, 0.28, 0.12), dark, rig,
                   "shin.L" if side == 1 else "shin.R")
    label = str(identity.get("name") or identity.get("species") or "YODDHA Character")
    bpy.ops.object.text_add(location=(0, 0.5, 2.55))
    title = bpy.context.object
    title.name = "Character Identity Label"
    title.data.body = label
    title.data.size = 0.16
    duration = 8.0
    if audio_path:
        with wave.open(str(audio_path), "rb") as source:
            duration = source.getnframes() / source.getframerate()
    animate_character(rig, mouth, duration, audio_path)

    # Camera, floor, and soft studio lighting make the preview renderable.
    bpy.ops.mesh.primitive_plane_add(size=200, location=(0, 0, 0))
    floor = bpy.context.object
    floor.name = "Studio Floor"
    floor.data.materials.append(make_material("Floor", (0.045, 0.055, 0.075)))
    bpy.ops.object.camera_add(location=(4.0, -7.5, 2.2))
    camera = bpy.context.object
    camera.name = "Character Camera"
    camera.rotation_euler = (Vector((0, 0, 1.25)) - camera.location).to_track_quat("-Z", "Y").to_euler()
    camera.data.lens = 52
    bpy.context.scene.camera = camera
    for name, location, energy, size in (
        ("Key Light", ( -3, -4, 5), 950, 4.0),
        ("Fill Light", (4, -2, 3), 500, 3.0),
        ("Rim Light", (0, 3, 4), 700, 2.5),
    ):
        bpy.ops.object.light_add(type="AREA", location=location)
        light = bpy.context.object
        light.name = name
        light.data.energy = energy
        light.data.shape = "DISK"
        light.data.size = size
        light.rotation_euler = (Vector((0, 0, 1.2)) - light.location).to_track_quat("-Z", "Y").to_euler()

    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE_NEXT"
    scene.render.resolution_x = 720
    scene.render.resolution_y = 1280
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "FFMPEG"
    scene.render.ffmpeg.format = "MPEG4"
    scene.render.ffmpeg.codec = "H264"
    output_dir.mkdir(parents=True, exist_ok=True)
    blend_path = output_dir / "yoddha_character.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    if preview:
        scene.render.filepath = str(output_dir / "character_preview")
        bpy.ops.render.render(animation=True)
    return blend_path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--identity", required=True)
    parser.add_argument("--audio")
    parser.add_argument("--output", default="artifacts/blender")
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    identity = json.loads(Path(args.identity).read_text(encoding="utf-8"))
    audio = Path(args.audio) if args.audio else None
    if audio and not audio.is_file():
        raise FileNotFoundError(audio)
    result = build_character(identity, Path(args.output), audio, args.preview)
    print(f"BLENDER_CHARACTER_PROJECT: {result}")


if __name__ == "__main__":
    main()
