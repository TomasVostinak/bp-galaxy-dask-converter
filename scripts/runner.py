import importlib
import json
import sys
import os
import xarray as xr
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.meta import REGISTERED_OPERATIONS
from scripts.models import RemoteDataset
from scripts.serialization import deserialize, serialize

def open_datasets(value, opened):
    if isinstance(value, str) and os.path.isfile(value):
        try:
            with open(value, "r", encoding="utf-8") as f:
                content = json.load(f)
            value = deserialize(content)
        except Exception:
            pass
    if isinstance(value, RemoteDataset):
        opened.append(value)
        return value.open()
    if isinstance(value, list):
        return [open_datasets(v, opened) for v in value]
    if isinstance(value, tuple):
        return tuple(open_datasets(v, opened) for v in value)
    if isinstance(value, dict):
        return {k: open_datasets(v, opened) for k, v in value.items()}
    return value

def save_datasets(value, source, suffix, job_id=None, custom_path=None):
    if isinstance(value, xr.Dataset):
        if source is None and not custom_path:
            raise RuntimeError("No input dataset or custom path provided, cannot determine where to save.")

        if custom_path:
            clean_name = (custom_path.strip().removesuffix(".zarr") + ".zarr")

            if "/" in clean_name:
                # for ex. "bp-galaxy/dataset.zarr"
                target_path = clean_name
            else:
                # for ex. "dataset.zarr" - save in the same bucket as source dataset
                if source and source.s3_path:
                    bucket_dir = os.path.dirname(source.s3_path)
                    target_path = (
                        f"{bucket_dir}/{clean_name}"
                        if bucket_dir
                        else clean_name
                    )
                else:
                    target_path = clean_name

            target = RemoteDataset(s3_path=target_path, s3=source.s3 if source else {})
        else:
            unique_suffix = f"{suffix}_{job_id}" if job_id else suffix
            target = source.derive(unique_suffix)
        target.save(value)
        print(f"Output saved to S3: {target.s3_path}")
        return target
    if isinstance(value, list):
        return [save_datasets(v, source, f"{suffix}_{i}", job_id, custom_path) for i, v in enumerate(value)]
    if isinstance(value, tuple):
        return tuple(save_datasets(v, source, f"{suffix}_{i}", job_id, custom_path) for i, v in enumerate(value))
    if isinstance(value, dict):
        return {k: save_datasets(v, source, f"{suffix}_{k}", job_id, custom_path) for k, v in value.items()}
    return value

def run(config):
    module_name = config.get("module", "operations")
    full_module_name = module_name if module_name.startswith("modules.") else f"modules.{module_name}"

    try:
        importlib.import_module(full_module_name)
    except ModuleNotFoundError as e:
        raise ModuleNotFoundError(
            f"Module '{full_module_name}' could not be found: {e}"
        )

    raw_name = config.get("operation")
    if raw_name.startswith(f"{module_name}_"):
        full_op_name = raw_name
    else:
        full_op_name = f"{module_name}_{raw_name}"

    if full_op_name not in REGISTERED_OPERATIONS:
        raise ValueError(
            f"Unknown operation: '{full_op_name}'."
        )
    
    operation = REGISTERED_OPERATIONS[full_op_name]
    job_id = config.get("job_id")
    custom_target_path = config.get("target_s3_path")

    opened = []
    raw_params = deserialize(config.get("params", {}))
    kwargs = open_datasets(raw_params, opened)

    operation["signature"].bind(**kwargs)

    print(f"Running operation '{full_op_name}' from module '{module_name}' (Job ID: {job_id}) with arguments: {list(kwargs)}...")
    result = operation["func"](**kwargs)

    source = opened[0] if opened else None
    
    saved_result = save_datasets(result, source, full_op_name, job_id=job_id, custom_path=custom_target_path)
    return serialize(saved_result)

def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python runner.py params.json")

    config_path = sys.argv[1]
    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    output = run(config)

    output_path = config.get("output_json", "output.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=4)

    print(f"Metadata written to {output_path}")

if __name__ == "__main__":
    main()
