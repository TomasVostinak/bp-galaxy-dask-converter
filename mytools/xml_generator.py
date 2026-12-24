import argparse
import importlib
import inspect
import json
from pathlib import Path
from typing import Dict, List, get_origin
import xml.etree.ElementTree as ET
from xml.dom import minidom
import xarray as xr

from meta import REGISTERED_OPERATIONS
import operations

OUTPUT_TOOLS_DIR = "mytools"
LOCAL_TOOL_CONF = "local_tool_conf.xml"

def map_type_to_galaxy(param_name, param):
    annotation = param.annotation
    default = param.default if param.default is not inspect.Parameter.empty else None
    origin = get_origin(annotation)

    attrs = {"name": param_name, "label": param_name.replace("_", " ").capitalize()}

    if annotation == xr.Dataset:
        attrs.update({"type": "data", "format": "json"})

    elif origin in (list, List):
        attrs.update({"type": "data", "format": "json", "multiple": "true"})
    elif origin in (dict, Dict) or annotation in (dict, Dict):
        default_val = json.dumps(default) if default else "{}"
        attrs.update({"type": "text", "area": "true", "value": default_val})
    elif annotation == float:
        attrs.update({"type": "float", "value": str(default if default is not None else 0.0)})
    elif annotation == int:
        attrs.update({"type": "integer", "value": str(default if default is not None else 0)})
    elif annotation == bool:
        attrs.update({"type": "boolean", "checked": "true" if default else "false"})
    else:
        attrs.update({"type": "text", "value": str(default if default is not None else "")})

    return ET.Element("param", attrs)

def build_configfile_content(func_name, sig, has_output_dataset):
    header_cheetah = []
    params_json_lines = []

    for p_name, param in sig.parameters.items():
        origin = get_origin(param.annotation)

        if param.annotation == xr.Dataset:
            params_json_lines.append(
                f'        "{p_name}": {{"__type__": "RemoteDataset", "manifest": "${p_name}"}}'
            )

        elif origin in (list, List):
            header_cheetah.extend([
                f"#set $items_{p_name} = []",
                f"#for $x in ${p_name}",
                f"    #silent $items_{p_name}.append('{{\"__type__\": \"RemoteDataset\", \"manifest\": \"' + str($x) + '\"}}')",
                "#end for",
            ])
            params_json_lines.append(
                f'        "{p_name}": [\n            #echo ", ".join($items_{p_name})#\n        ]'
            )

        elif origin in (dict, Dict) or param.annotation in (dict, Dict):
            params_json_lines.append(f'        "{p_name}": ${p_name}')
        elif param.annotation in (int, float):
            params_json_lines.append(f'        "{p_name}": ${p_name}')
        elif param.annotation == bool:
            params_json_lines.append(f'        "{p_name}": #echo str(${p_name}).lower()#')
        else:
            params_json_lines.append(f'        "{p_name}": "${p_name}"')

    params_body = ",\n".join(params_json_lines)
    prefix = "\n".join(header_cheetah) + ("\n" if header_cheetah else "")

    target_path_cheetah = '"$target_s3_path"' if has_output_dataset else '""'

    config_template = (
        prefix
        + "{\n"
        + f'    "operation": "{func_name}",\n'
        + f'    "job_id": "$__job_id__",\n'
        + f'    "target_s3_path": {target_path_cheetah},\n'
        + '    "params": {\n'
        + f"{params_body}\n"
        + "    },\n"
        + '    "output_json": "$output"\n'
        + "}"
    )

    return config_template

def generate_tool_xml(op_info):
    func_name = op_info["name"]
    desc = op_info["description"].strip()
    sig = op_info["signature"]

    # main tag <tool>
    tool = ET.Element("tool", id=func_name, name=func_name.replace("_", " ").title(), version="1.0.0")

    # subtag <description>
    ET.SubElement(tool, "description").text = desc

    # subtag <inputs>
    inputs_elem = ET.SubElement(tool, "inputs")

    for p_name, param in sig.parameters.items():
        # append parameter <param> to inputs
        inputs_elem.append(map_type_to_galaxy(p_name, param))

    # Determine if the operation has an output dataset based on the return type
    ret_type = sig.return_annotation
    has_output_dataset = (ret_type == xr.Dataset) or (get_origin(ret_type) in (list, List))

    if has_output_dataset:
        inputs_elem.append(
            ET.Element(
                "param",
                name="target_s3_path",
                type="text",
                value="",
                optional="true",
                label="Output S3 path (optional)",
                help="Leave empty for automatic naming based on job ID",
            )
        )

    # subtag <configfiles> with one <configfile>
    configfiles_elem = ET.SubElement(tool, "configfiles")
    ET.SubElement(configfiles_elem, "configfile", name="params_json")

    # subtag <outputs> and <data>
    outputs_elem = ET.SubElement(tool, "outputs")
    ET.SubElement(outputs_elem, "data", name="output", format="json", label="${tool.name} on ${on_string}")

    # subtag <command>
    ET.SubElement(tool, "command", detect_errors="exit_code")

    # subtag <help>
    help_elem = ET.SubElement(tool, "help")
    help_elem.text = desc or f"Automatically generated Galaxy tool for operation {func_name}."

    # pretty-print the XML
    raw_xml = ET.tostring(tool, encoding="utf-8")
    parsed = minidom.parseString(raw_xml)

    # add CDATA section for configfile
    cfg_node = parsed.getElementsByTagName("configfile")[0]
    config_text = build_configfile_content(func_name, sig, has_output_dataset)
    cfg_node.appendChild(parsed.createCDATASection("\n" + config_text + "\n"))

    # add CDATA section for command
    cmd_node = parsed.getElementsByTagName("command")[0]
    cmd_node.appendChild(parsed.createCDATASection("\npython '$__tool_directory__/runner.py' '$params_json'\n"))

    return parsed.toprettyxml(indent="    ")

def generate_local_tool_conf(registered_ops, section_id, section_name):
    toolbox = ET.Element("toolbox", monitor="true")
    section = ET.SubElement(toolbox, "section", id=section_id, name=section_name)

    for op_name in registered_ops.keys():
        tool_file_path = f"mytools/tool_{op_name}.xml"
        ET.SubElement(section, "tool", file=tool_file_path)

    raw_xml = ET.tostring(toolbox, encoding="utf-8")
    return minidom.parseString(raw_xml).toprettyxml(indent="    ")

def main():
    parser = argparse.ArgumentParser(description="Generate Galaxy tool XMLs from registered operations.")
    parser.add_argument("--module", default="operations", help="Name of Python module containing operations (default: 'operations')")
    args = parser.parse_args()

    try:
        importlib.import_module(args.module)
    except ModuleNotFoundError as e:
        raise SystemExit(f"ERROR: Module '{args.module}' not found: {e}")

    output_dir = Path(OUTPUT_TOOLS_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)

    section_id = args.module.lower()
    section_name = args.module.replace("_", " ").title()

    print(f"Exporting {len(REGISTERED_OPERATIONS)} operations from module '{args.module}' to section '{section_name}'...")
    for name, op_info in REGISTERED_OPERATIONS.items():
        xml_content = generate_tool_xml(op_info)
        file_path = output_dir / f"tool_{name}.xml"
        file_path.write_text(xml_content, encoding="utf-8")
        print(f" -> Generated file: {file_path}")

    conf_content = generate_local_tool_conf(REGISTERED_OPERATIONS, section_id, section_name)
    with open(LOCAL_TOOL_CONF, "w", encoding="utf-8") as f:
        f.write(conf_content)
    print(f" -> Generated tool configuration file: {LOCAL_TOOL_CONF} (Section: '{section_name}')")

if __name__ == "__main__":
    main()
