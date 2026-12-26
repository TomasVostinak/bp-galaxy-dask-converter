import importlib
import inspect
import json
from pathlib import Path
import sys
from typing import Dict, List, get_args, get_origin
import xml.etree.ElementTree as ET
from xml.dom import minidom
import xarray as xr

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.meta import REGISTERED_OPERATIONS

OUTPUT_TOOLS_DIR = "mytools"
LOCAL_TOOL_CONF = "local_tool_conf.xml"

def is_dict_of_datasets(annotation):
    origin = get_origin(annotation)
    args = get_args(annotation)
    return (
        origin in (dict, Dict)
        and len(args) == 2
        and (args[1] == xr.Dataset or args[1] is xr.Dataset)
    )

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

def build_configfile_content(module_name, func_name, sig, has_output_dataset):
    header_cheetah = ["#import ast#", "#import json#"]
    params_json_lines = []

    for p_name, param in sig.parameters.items():
        origin = get_origin(param.annotation)

        if is_dict_of_datasets(param.annotation):
            rep_name = f"repeat_{p_name}"
            header_cheetah.extend([
                f"#set $entries_{p_name} = []",
                f"#for $item in ${rep_name}",
                f"    #silent $entries_{p_name}.append('\"' + str($item.key) + '\": {{\"__type__\": \"RemoteDataset\", \"manifest\": \"' + str($item.dataset) + '\"}}')",
                "#end for",
            ])
            params_json_lines.append(
                f'        "{p_name}": {{\n            #echo ", ".join($entries_{p_name})#\n        }}'
            )

        elif param.annotation == xr.Dataset:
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
            header_cheetah.extend([
                f"#set $raw_{p_name} = str(${p_name}).strip()#",
                f"#set $val_{p_name} = '{{}}'#",
                f"#if $raw_{p_name}#",
                f"    #try#",
                f"        #set $parsed_{p_name} = $ast.literal_eval($raw_{p_name})#",
                f"        #set $val_{p_name} = $json.dumps($parsed_{p_name})#",
                f"    #except#",
                f"        #set $val_{p_name} = '{{}}'#",
                f"    #end try#",
                f"#end if#",
            ])
            params_json_lines.append(f'        "{p_name}": #echo $val_{p_name}#')

        elif param.annotation in (int, float):
            params_json_lines.append(f'        "{p_name}": ${p_name}')
        elif param.annotation == bool:
            params_json_lines.append(f'        "{p_name}": #echo str(${p_name}).lower()#')
        else:
            params_json_lines.append(f'        "{p_name}": "${p_name}"')

    if has_output_dataset:
        header_cheetah.append("#set $custom_path = str($target_s3_path) if $target_s3_path else ''#")
        target_path_cheetah = '"$custom_path"'
    else:
        target_path_cheetah = '""'

    params_body = ",\n".join(params_json_lines)
    prefix = "\n".join(header_cheetah) + ("\n" if header_cheetah else "")

    config_template = (
        prefix
        + "{\n"
        + f'    "module": "{module_name}",\n'
        + f'    "operation": "{func_name}",\n'
        + '    "job_id": "$output.id",\n'
        + f'    "target_s3_path": {target_path_cheetah},\n'
        + '    "params": {\n'
        + f"{params_body}\n"
        + "    },\n"
        + '    "output_json": "$output"\n'
        + "}"
    )

    return config_template

def generate_tool_xml(module_name, op_info):
    func_name = op_info["name"]
    desc = op_info["description"].strip()
    sig = op_info["signature"]

    # main tag <tool>
    tool_id = f"{module_name}_{func_name}"
    tool = ET.Element("tool", id=tool_id, name=func_name.replace("_", " ").title(), version="1.0.0")

    # subtag <description>
    ET.SubElement(tool, "description").text = desc

    # subtag <inputs>
    inputs_elem = ET.SubElement(tool, "inputs")

    # subtag <repeat> for dict of datasets, or <param> for other types
    for p_name, param in sig.parameters.items():
        if is_dict_of_datasets(param.annotation):
            repeat_elem = ET.SubElement(
                inputs_elem,
                "repeat",
                name=f"repeat_{p_name}",
                title=f"{p_name.replace('_', ' ').title()} Entry",
                min="1",
                default="2",
            )
            repeat_elem.append(
                ET.Element("param", name="key", type="text", value="item", label="Key / Name")
            )
            repeat_elem.append(
                ET.Element("param", name="dataset", type="data", format="json", label="Dataset")
            )
        else:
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
    config_text = build_configfile_content(module_name, func_name, sig, has_output_dataset)
    cfg_node.appendChild(parsed.createCDATASection("\n" + config_text + "\n"))

    # add CDATA section for command
    cmd_node = parsed.getElementsByTagName("command")[0]
    cmd_node.appendChild(parsed.createCDATASection("\npython '$__tool_directory__/../scripts/runner.py' '$params_json'\n"))

    return parsed.toprettyxml(indent="    ")

def generate_local_tool_conf(registered_ops):
    toolbox = ET.Element("toolbox", monitor="true")

    for mod_name, ops in registered_ops.items():
        section_id = mod_name.lower()
        section_name = mod_name.replace("_", " ").title()
        section = ET.SubElement(toolbox, "section", id=section_id, name=section_name)

        for op_info in ops:
            tool_file_path = f"mytools/tool_{mod_name}_{op_info['name']}.xml"
            ET.SubElement(section, "tool", file=tool_file_path)

    raw_xml = ET.tostring(toolbox, encoding="utf-8")
    return minidom.parseString(raw_xml).toprettyxml(indent="    ")

def main():
    modules_path = ROOT_DIR / "modules"
    if not modules_path.is_dir():
        print(f"Error: Directory '{modules_path}' does not exist.")
        sys.exit(1)

    output_dir = ROOT_DIR / OUTPUT_TOOLS_DIR
    output_dir.mkdir(parents=True, exist_ok=True)

    print("Discovering and importing modules from 'modules/'...")

    # Discover all python files in modules/ directory
    module_files = sorted([f for f in modules_path.glob("*.py") if not f.name.startswith("__")])

    if not module_files:
        print("Warning: No Python modules found in 'modules/'.")
        sys.exit(0)

    for mod_file in module_files:
        mod_name = mod_file.stem
        try:
            importlib.import_module(f"modules.{mod_name}")
            print(f"Loaded module: 'modules.{mod_name}'")
        except Exception as e:
            print(f"Failed to load module 'modules.{mod_name}': {e}")
            sys.exit(1)

    # Group registered operations by module name
    grouped_tools = {}
    for full_key, op_info in REGISTERED_OPERATIONS.items():
        mod_name = op_info.get("module") or op_info["func"].__module__.split(".")[-1]
        grouped_tools.setdefault(mod_name, []).append(op_info)

    print(f"\nGenerating Galaxy tool definitions for {len(grouped_tools)} module(s)...")

    # Generate XML files
    total_tools = 0
    for mod_name, ops in grouped_tools.items():
        print(f"\n[Module: {mod_name}] ({len(ops)} operations):")
        for op_info in ops:
            xml_content = generate_tool_xml(mod_name, op_info)
            tool_filename = f"tool_{mod_name}_{op_info['name']}.xml"
            file_path = output_dir / tool_filename
            file_path.write_text(xml_content, encoding="utf-8")
            print(f"  -> Generated: {tool_filename}")
            total_tools += 1

    # Generate local_tool_conf.xml
    conf_content = generate_local_tool_conf(grouped_tools)
    conf_file_path = ROOT_DIR / LOCAL_TOOL_CONF
    conf_file_path.write_text(conf_content, encoding="utf-8")

    print(f"\nSuccessfully generated {total_tools} tool(s).")
    print(f"Updated Galaxy configuration file: {LOCAL_TOOL_CONF}")

if __name__ == "__main__":
    main()
