"""Structural checks for the optional Blender-native character rig builder."""
import ast
from pathlib import Path


def test_blender_character_builder_contains_rig_walk_and_audio_lipsync():
    source = Path("blender/yoddha_character.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = {node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    assert {"create_rig", "animate_character", "audio_envelope", "build_character"} <= functions
    assert "upper_arm.L" in source and "thigh.L" in source
    assert "keyframe_insert" in source
    assert "Lip-sync" in source
    assert "YODDHA_CharacterRig" in source
