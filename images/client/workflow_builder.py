"""Build the active Moody Krea 2 text-to-image workflow."""

from __future__ import annotations

import math
import secrets
from typing import Any


DEFAULT_UNET = "moodyKrea2Mix_v70BF16.safetensors"
DEFAULT_CLIP = "qwen3vl_4b_bf16.safetensors"
DEFAULT_CLIP_TYPE = "krea2"
DEFAULT_VAE = "qwen_image_vae.safetensors"
DEFAULT_WIDTH = 1024
DEFAULT_HEIGHT = 1536
DEFAULT_STEPS = 8
DEFAULT_CFG = 1.0
DEFAULT_SAMPLER = "euler_ancestral"
DEFAULT_SCHEDULER = "beta"
DEFAULT_DENOISE = 1.0
MAX_SEED = 0xFFFFFFFFFFFFFFFF
ONE_PASS_VARIANT = "one_pass"
MINIMAL_TWO_STAGE_VARIANT = "minimal_two_stage"
MINIMAL_TWO_STAGE_WIDTH = 1024
MINIMAL_TWO_STAGE_HEIGHT = 1536
MINIMAL_TWO_STAGE_INITIAL_WIDTH = 768
MINIMAL_TWO_STAGE_INITIAL_HEIGHT = 1152
MINIMAL_TWO_STAGE_SCALE = 4 / 3


def _string(settings: dict[str, Any], key: str, default: str) -> str:
    value = settings.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Generation setting '{key}' must be a non-empty string.")
    return value.strip()


def _integer(settings: dict[str, Any], key: str, default: int) -> int:
    value = settings.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Generation setting '{key}' must be an integer.")
    return value


def _number(settings: dict[str, Any], key: str, default: float) -> float:
    value = settings.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Generation setting '{key}' must be a number.")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"Generation setting '{key}' must be finite.")
    return result


def _loras_from_generation(generation: dict[str, Any]) -> list[dict[str, Any]]:
    loras: list[dict[str, Any]] = []
    seen: set[str] = set()

    items = generation.get("loras")
    if not isinstance(items, list):
        raise ValueError("Resolved generation field 'loras' must be a list.")
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(
                f"Resolved generation field 'loras[{index}]' must be an object."
            )
        filename = item.get("file")
        if not isinstance(filename, str) or not filename.strip():
            raise ValueError(
                f"Resolved generation field 'loras[{index}].file' must be a non-empty string."
            )
        filename = filename.strip()
        if filename in seen:
            raise ValueError(f"LoRA '{filename}' appears more than once in the generation.")

        strength = item.get("strength")
        if isinstance(strength, bool) or not isinstance(strength, (int, float)):
            raise ValueError(
                f"Resolved generation field 'loras[{index}].strength' must be a number."
            )
        strength = float(strength)
        if not math.isfinite(strength):
            raise ValueError(
                f"Resolved generation field 'loras[{index}].strength' must be finite."
            )

        seen.add(filename)
        loras.append({"file": filename, "strength": strength})

    return loras


def build_krea2_workflow(
    generation: dict[str, Any],
    prompt: str,
    seed: int | None = None,
) -> dict[str, Any]:
    """Return a ComfyUI API workflow from a resolved generation config."""
    if not isinstance(generation, dict):
        raise ValueError("Resolved generation must be a JSON object.")
    if generation.get("schema_version") != 1:
        raise ValueError("Resolved generation schema_version must be 1.")
    settings = generation.get("settings")
    if not isinstance(settings, dict):
        raise ValueError("Resolved generation field 'settings' must be an object.")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Prompt cannot be empty.")
    prompt = prompt.strip()
    if "kirapop" in prompt.casefold():
        raise ValueError(
            "Prompt contains the internal KiraPop style name. Describe the visual "
            "treatment directly; never send that token to the image model."
        )

    if seed is None:
        seed = secrets.randbits(64)
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= MAX_SEED:
        raise ValueError(f"Seed must be between 0 and {MAX_SEED}.")

    unet = _string(settings, "unet", DEFAULT_UNET)
    clip_name = _string(settings, "clip", DEFAULT_CLIP)
    clip_type = _string(settings, "clip_type", DEFAULT_CLIP_TYPE)
    vae = _string(settings, "vae", DEFAULT_VAE)
    weight_dtype = _string(settings, "unet_weight_dtype", "default")
    filename_prefix = _string(settings, "filename_prefix", "Krea2")
    width = _integer(settings, "width", DEFAULT_WIDTH)
    height = _integer(settings, "height", DEFAULT_HEIGHT)
    steps = _integer(settings, "steps", DEFAULT_STEPS)
    cfg = _number(settings, "cfg", DEFAULT_CFG)
    sampler = _string(settings, "sampler_name", DEFAULT_SAMPLER)
    scheduler = _string(settings, "scheduler", DEFAULT_SCHEDULER)
    denoise = _number(settings, "denoise", DEFAULT_DENOISE)
    workflow_variant = _string(settings, "workflow_variant", ONE_PASS_VARIANT)

    if width <= 0 or height <= 0 or width % 8 or height % 8:
        raise ValueError("Generation width and height must be positive multiples of 8.")
    if not 1 <= steps <= 1000:
        raise ValueError("Generation steps must be between 1 and 1000.")
    if cfg < 0:
        raise ValueError("Generation cfg cannot be negative.")
    if not 0 <= denoise <= 1:
        raise ValueError("Generation denoise must be between 0 and 1.")
    if workflow_variant not in {ONE_PASS_VARIANT, MINIMAL_TWO_STAGE_VARIANT}:
        raise ValueError(
            "Generation workflow_variant must be 'one_pass' or 'minimal_two_stage'."
        )
    if workflow_variant == MINIMAL_TWO_STAGE_VARIANT and (
        width != MINIMAL_TWO_STAGE_WIDTH or height != MINIMAL_TWO_STAGE_HEIGHT
    ):
        raise ValueError(
            "Generation workflow_variant 'minimal_two_stage' requires final dimensions "
            f"{MINIMAL_TWO_STAGE_WIDTH}x{MINIMAL_TWO_STAGE_HEIGHT} so its "
            f"{MINIMAL_TWO_STAGE_SCALE:g}x latent upscale is exact."
        )

    loras = _loras_from_generation(generation)
    workflow: dict[str, Any] = {
        "52": {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": unet, "weight_dtype": weight_dtype},
            "_meta": {"title": "Load Moody Krea 2 V7 BF16"},
        },
        "53": {
            "class_type": "CLIPLoader",
            "inputs": {
                "clip_name": clip_name,
                "type": clip_type,
                "device": "default",
            },
            "_meta": {"title": "Load Krea 2 Text Encoder"},
        },
        "58": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": vae},
            "_meta": {"title": "Load Krea 2 VAE"},
        },
        "51": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": prompt, "clip": ["53", 0]},
            "_meta": {"title": "Encode Prompt"},
        },
        "55": {
            "class_type": "ConditioningZeroOut",
            "inputs": {"conditioning": ["51", 0]},
            "_meta": {"title": "Zero Negative Conditioning"},
        },
        "57": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": width, "height": height, "batch_size": 1},
            "_meta": {"title": "Empty Latent"},
        },
        "54": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": steps,
                "cfg": cfg,
                "sampler_name": sampler,
                "scheduler": scheduler,
                "denoise": denoise,
                "model": ["52", 0],
                "positive": ["51", 0],
                "negative": ["55", 0],
                "latent_image": ["57", 0],
            },
            "_meta": {"title": "Sample Krea 2"},
        },
        "56": {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["54", 0], "vae": ["58", 0]},
            "_meta": {"title": "Decode Image"},
        },
        "29": {
            "class_type": "SaveImage",
            "inputs": {"filename_prefix": filename_prefix, "images": ["56", 0]},
            "_meta": {"title": "Save Image"},
        },
    }

    model_source: list[Any] = ["52", 0]
    for index, lora in enumerate(loras):
        node_id = str(100 + index)
        workflow[node_id] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "lora_name": lora["file"],
                "strength_model": lora["strength"],
                "model": model_source,
            },
            "_meta": {"title": f"LoRA: {lora['file']}"},
        }
        model_source = [node_id, 0]

    workflow["54"]["inputs"]["model"] = model_source

    if workflow_variant == MINIMAL_TWO_STAGE_VARIANT:
        workflow["57"]["inputs"].update(
            {
                "width": MINIMAL_TWO_STAGE_INITIAL_WIDTH,
                "height": MINIMAL_TWO_STAGE_INITIAL_HEIGHT,
            }
        )
        workflow["54"] = {
            "class_type": "KSamplerAdvanced",
            "inputs": {
                "add_noise": "enable",
                "noise_seed": seed,
                "steps": 8,
                "cfg": 1.0,
                "sampler_name": "er_sde",
                "scheduler": "simple",
                "start_at_step": 0,
                "end_at_step": 8,
                "return_with_leftover_noise": "enable",
                "model": model_source,
                "positive": ["51", 0],
                "negative": ["55", 0],
                "latent_image": ["57", 0],
            },
            "_meta": {"title": "Creator Minimal First Pass"},
        }
        workflow["59"] = {
            "class_type": "LatentUpscaleBy",
            "inputs": {
                "upscale_method": "bicubic",
                "scale_by": MINIMAL_TWO_STAGE_SCALE,
                "samples": ["54", 0],
            },
            "_meta": {"title": "Latent Upscale to 1024x1536"},
        }
        workflow["60"] = {
            "class_type": "KSamplerAdvanced",
            "inputs": {
                "add_noise": "enable",
                "noise_seed": seed,
                "steps": 9,
                "cfg": 1.0,
                "sampler_name": "dpmpp_2m_sde",
                "scheduler": "sgm_uniform",
                "start_at_step": 4,
                "end_at_step": 999,
                "return_with_leftover_noise": "disable",
                "model": model_source,
                "positive": ["51", 0],
                "negative": ["55", 0],
                "latent_image": ["59", 0],
            },
            "_meta": {"title": "Creator Minimal Refinement Pass"},
        }
        workflow["56"]["inputs"]["samples"] = ["60", 0]

    return workflow


def build_job_payload(
    generation: dict[str, Any],
    prompt: str,
    seed: int | None = None,
) -> dict[str, Any]:
    """Wrap the workflow in the input shape expected by worker-comfyui."""
    return {"input": {"workflow": build_krea2_workflow(generation, prompt, seed=seed)}}
