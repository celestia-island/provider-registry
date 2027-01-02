#!/usr/bin/env python3
"""Structural validator for MDD (Model Deployment Descriptor) TOML files.

Mirrors the schema v1 in plana-celestia-types (MddDescriptor et al.).
Usage: python3 scripts/validate_descriptors.py [path ...]  (default: descriptors/)
Exit code 0 = all files valid; 1 = violations found.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import tomllib

ENUMS: dict[str, set[str]] = {
    "component_kind": {"encoder", "dit", "vae", "decoder", "tokenizer", "other"},
    "dtype": {"f32", "f16", "bf16", "i8", "u8", "token_ids", "text", "other"},
    "engine": {
        "llama_cpp", "vllm", "sglang", "candle", "ollama",
        "cloud", "external_api", "native",
    },
    "entry_kind": {"file", "url", "registry", "gguf"},
    "runtime_status": {"ready", "planned", "unavailable"},
    "pipeline_phase": {"pre", "iterative", "post"},
    "task_kind": {
        "text_generation", "embedding", "image_generation",
        "video_generation", "audio_generation", "other",
    },
    "placement": {"single_card", "multi_card", "cloud", "external"},
}

REQUIRED_TOP = ("schema_version", "model", "components", "deploy", "scale")


def err(errors: list[str], path: Path, msg: str) -> None:
    errors.append(f"{path}: {msg}")


def check_string(
    d: dict[str, Any],
    key: str,
    where: str,
    errors: list[str],
    path: Path,
    *,
    required: bool = True,
    non_empty: bool = False,
) -> str | None:
    if key not in d:
        if required:
            err(errors, path, f"missing required key '{key}' in {where}")
        return None
    val = d[key]
    if not isinstance(val, str):
        err(errors, path, f"'{key}' in {where} must be a string")
        return None
    if non_empty and not val.strip():
        err(errors, path, f"'{key}' in {where} must be a non-empty string")
        return None
    return val


def check_enum(
    d: dict[str, Any],
    key: str,
    enum_name: str,
    where: str,
    errors: list[str],
    path: Path,
) -> None:
    val = d.get(key)
    allowed = ENUMS[enum_name]
    if not isinstance(val, str) or val not in allowed:
        err(errors, path, f"{where}.{key} '{val}' not in {sorted(allowed)}")


def check_table(
    parent: dict[str, Any],
    key: str,
    where: str,
    errors: list[str],
    path: Path,
    *,
    required: bool = True,
) -> dict[str, Any] | None:
    if key not in parent:
        if required:
            err(errors, path, f"missing required table '{key}' in {where}")
        return None
    val = parent[key]
    if not isinstance(val, dict):
        err(errors, path, f"'{key}' in {where} must be a table")
        return None
    return val


def validate_quantization(q: Any, rwhere: str, errors: list[str], path: Path) -> None:
    if not isinstance(q, dict) or "id" not in q or "bits" not in q:
        err(errors, path, f"{rwhere}: quantization entries need id+bits")
        return
    check_string(q, "id", f"{rwhere}.quantization", errors, path, non_empty=True)
    bits = q.get("bits")
    if isinstance(bits, bool) or not isinstance(bits, int) or bits not in range(1, 65):
        err(errors, path, f"{rwhere}: quantization bits must be an integer in 1..64")


def validate_runtime(rt: Any, rwhere: str, errors: list[str], path: Path) -> None:
    if not isinstance(rt, dict):
        err(errors, path, f"{rwhere} must be a table")
        return
    check_enum(rt, "engine", "engine", rwhere, errors, path)
    check_enum(rt, "status", "runtime_status", rwhere, errors, path)
    entry = rt.get("entry")
    if not isinstance(entry, dict) or not isinstance(entry.get("kind"), str) or entry.get("kind") not in ENUMS["entry_kind"]:
        err(errors, path, f"{rwhere}: entry.kind required and must be in {sorted(ENUMS['entry_kind'])}")
        check_string({}, "path", f"{rwhere}.entry", errors, path, non_empty=True)
    else:
        check_string(entry, "path", f"{rwhere}.entry", errors, path, non_empty=True)
    quants = rt.get("quantizations", [])
    if not isinstance(quants, list):
        err(errors, path, f"{rwhere}.quantizations must be an array")
    else:
        for q in quants:
            validate_quantization(q, rwhere, errors, path)
    hw = rt.get("hardware")
    if hw is not None and not isinstance(hw, dict):
        err(errors, path, f"{rwhere}: hardware must be a table")


def validate_component(
    comp: Any,
    where: str,
    comp_ids: set[str],
    errors: list[str],
    path: Path,
) -> None:
    if not isinstance(comp, dict):
        err(errors, path, f"{where} must be a table")
        return
    cid = check_string(comp, "id", where, errors, path, non_empty=True)
    if cid is not None and cid in comp_ids:
        err(errors, path, f"duplicate component id '{cid}'")
    check_enum(comp, "kind", "component_kind", where, errors, path)
    deps = comp.get("dependencies", [])
    if not isinstance(deps, list):
        err(errors, path, f"{where}: dependencies must be an array")
    else:
        for dep in deps:
            if not isinstance(dep, str) or dep not in comp_ids:
                err(errors, path, f"{where}: dependency '{dep}' is not a known component id")
    if cid is not None:
        comp_ids.add(cid)
    for io_kind in ("inputs", "outputs"):
        io_list = comp.get(io_kind, [])
        if not isinstance(io_list, list):
            err(errors, path, f"{where}.{io_kind} must be an array")
            continue
        for io in io_list:
            if not isinstance(io, dict) or "name" not in io or "dtype" not in io:
                err(errors, path, f"{where}: {io_kind} entries need name+dtype")
                continue
            check_string(io, "name", f"{where}.{io_kind}", errors, path, non_empty=True)
            if not isinstance(io.get("dtype"), str) or io.get("dtype") not in ENUMS["dtype"]:
                err(errors, path, f"{where}: {io_kind} dtype '{io.get('dtype')}' invalid")
    runtimes = comp.get("runtimes", [])
    if not isinstance(runtimes, list) or not runtimes:
        err(errors, path, f"{where}: runtimes must be a non-empty array")
    else:
        for j, rt in enumerate(runtimes):
            validate_runtime(rt, f"{where}.runtimes[{j}]", errors, path)


def validate_deploy(deploy: dict[str, Any], errors: list[str], path: Path) -> None:
    pipeline = deploy.get("pipeline", [])
    if not isinstance(pipeline, list):
        err(errors, path, "deploy.pipeline must be an array of tables")
    else:
        seen_stages: set[str] = set()
        for i, stage in enumerate(pipeline):
            swhere = f"deploy.pipeline[{i}]"
            if not isinstance(stage, dict):
                err(errors, path, f"{swhere} must be a table")
                continue
            sid = check_string(stage, "id", swhere, errors, path, non_empty=True)
            if sid is not None:
                if sid in seen_stages:
                    err(errors, path, f"{swhere}: duplicate stage id '{sid}'")
                seen_stages.add(sid)
            check_enum(stage, "phase", "pipeline_phase", swhere, errors, path)
    api = check_table(deploy, "api", "deploy", errors, path)
    if api is None:
        return
    check_enum(api, "task", "task_kind", "deploy.api", errors, path)
    for side in ("submit", "result"):
        schema = check_table(api, side, "deploy.api", errors, path, required=False)
        if schema is None:
            continue
        check_string(schema, "name", f"deploy.api.{side}", errors, path)
        params = schema.get("params", [])
        if not isinstance(params, list):
            err(errors, path, f"deploy.api.{side}.params must be an array")
            continue
        for p in params:
            if not isinstance(p, dict) or "name" not in p or "dtype" not in p:
                err(errors, path, f"deploy.api.{side}.params entries need name+dtype")
                continue
            check_string(p, "name", f"deploy.api.{side}.params", errors, path, non_empty=True)
            check_string(p, "dtype", f"deploy.api.{side}.params", errors, path, non_empty=True)


def validate_scale(scale: dict[str, Any], errors: list[str], path: Path) -> None:
    tiers = scale.get("tiers", [])
    if not isinstance(tiers, list) or not tiers:
        err(errors, path, "scale.tiers must be a non-empty array of tables")
        return
    seen_tiers: set[str] = set()
    for i, tier in enumerate(tiers):
        twhere = f"scale.tiers[{i}]"
        if not isinstance(tier, dict):
            err(errors, path, f"{twhere} must be a table")
            continue
        tid = check_string(tier, "id", twhere, errors, path, non_empty=True)
        if tid is not None:
            if tid in seen_tiers:
                err(errors, path, f"{twhere}: duplicate tier id '{tid}'")
            seen_tiers.add(tid)
        engines = tier.get("engines", [])
        if not isinstance(engines, list):
            err(errors, path, f"{twhere}: engines must be an array")
        else:
            for eng in engines:
                if not isinstance(eng, str) or eng not in ENUMS["engine"]:
                    err(errors, path, f"{twhere}: engine '{eng}' invalid")
        check_enum(tier, "placement", "placement", twhere, errors, path)


def validate(path: Path) -> list[str]:
    errors: list[str] = []
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        return [f"{path}: TOML parse error: {e}"]

    for key in REQUIRED_TOP:
        if key not in data:
            err(errors, path, f"missing required top-level key '{key}'")

    if "schema_version" in data:
        sv = data["schema_version"]
        if isinstance(sv, bool) or sv != 1:
            err(errors, path, f"unsupported schema_version {sv}")

    model = check_table(data, "model", "top-level", errors, path)
    if model is not None:
        check_string(model, "id", "model", errors, path, non_empty=True)
        check_string(model, "name", "model", errors, path, non_empty=True)
        check_string(model, "architecture", "model", errors, path, non_empty=True)

    components = data.get("components")
    if not isinstance(components, list) or not components:
        if "components" in data:
            err(errors, path, "components must be a non-empty array of tables")
    else:
        comp_ids: set[str] = set()
        for i, comp in enumerate(components):
            validate_component(comp, f"components[{i}]", comp_ids, errors, path)

    deploy = check_table(data, "deploy", "top-level", errors, path)
    if deploy is not None:
        validate_deploy(deploy, errors, path)

    scale = check_table(data, "scale", "top-level", errors, path)
    if scale is not None:
        validate_scale(scale, errors, path)

    return errors


def main(argv: list[str]) -> int:
    roots = [Path(p) for p in argv] if argv else [Path("descriptors")]
    files: list[Path] = []
    for root in roots:
        if root.is_file():
            files.append(root)
        elif root.is_dir():
            files.extend(sorted(root.rglob("*.toml")))
        else:
            print(f"{root}: no such file or directory", file=sys.stderr)
            return 1
    failures = 0
    for f in files:
        for msg in validate(f):
            print(msg, file=sys.stderr)
            failures += 1
    print(f"validated {len(files)} descriptor(s), {failures} violation(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
