"""Frozen Phase C contracts: CC0 rigged 3D characters, armature-safe normalization, and Godot AnimationPlayer."""

from __future__ import annotations

from dataclasses import dataclass

# Blender normalization modes for rigged vs rigid/voxel models
PRESERVE_RIG_MODES: tuple[str, ...] = ("auto", "always", "never")
DEFAULT_PRESERVE_RIG: str = "auto"

# Canonical locomotion/combat states supported by EntityModelLoader
CANONICAL_ANIM_STATES: tuple[str, ...] = ("idle", "walk", "run", "jump", "swim", "tread", "attack", "hurt")

# Substring patterns (case-insensitive) used to map imported GLB AnimationPlayer clips
# to canonical states in Godot EntityModelLoader.
ANIM_CLIP_PATTERNS: dict[str, tuple[str, ...]] = {
    "idle": ("idle", "stand", "breath", "rest", "t-pose", "tpose"),
    "walk": ("walk", "stride", "patrol"),
    "run": ("run", "sprint", "jog", "dash"),
    "jump": ("jump", "leap", "hop", "air", "fall"),
    "swim": ("swim", "stroke", "paddle", "crawl"),
    "tread": ("tread", "float", "hover_water"),
    "attack": ("attack", "slash", "swing", "punch", "kick", "strike", "shoot", "cast"),
    "hurt": ("hurt", "hit", "damage", "flinch", "stagger", "death", "die"),
}

# Built-in CC0 rigged character pack IDs (e.g. Quaternius / Kenney animated characters)
CC0_RIGGED_PACK_IDS: tuple[str, ...] = (
    "quaternius-universal-character",
    "quaternius-cute-monsters",
    "quaternius-modular-hero",
    "kenney-animated-characters",
)


@dataclass(frozen=True)
class RiggedNormalizeStats:
    """Structured output returned by Blender normalize when inspecting/preserving armatures."""

    has_armature: bool
    bone_count: int
    animation_count: int
    rig_preserved: bool
    triangle_count: int
    height_m: float
