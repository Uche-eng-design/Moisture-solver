"""Helpers for Cast exports and 2025.1 in-application API scripts."""

from __future__ import annotations

from dataclasses import dataclass
from collections import defaultdict
from pathlib import Path
from typing import Iterable
import json

from cast_results import CastTemperatureData, TemperatureSample


@dataclass(frozen=True)
class RegionTemperature:
    region: str
    time_s: float
    mean_temperature_c: float
    sample_count: int
    weighting: str


@dataclass(frozen=True)
class CastH3DManifestEntry:
    path: Path
    bytes_on_disk: int
    bytes_recorded: int | None


@dataclass(frozen=True)
class CastRunManifest:
    manifest_path: Path
    run_folder: Path
    model_path: Path | None
    created_utc: str
    h3d_files: tuple[CastH3DManifestEntry, ...]


def load_cast_run_manifest(path: str | Path) -> CastRunManifest:
    """Read a Foundry manifest and verify each listed H3D still matches its inventory.

    This checks manifest structure and file presence/size only. It does not
    inspect H3D result content, units, frames, part coverage, or correctness.
    Relative paths are resolved against the manifest directory.
    """
    manifest_path = Path(path).expanduser().resolve()
    try:
        with manifest_path.open("r", encoding="utf-8-sig") as stream:
            data = json.load(stream)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read Cast run manifest {manifest_path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("manifest_schema") != "foundry-cast-run-manifest/1":
        raise ValueError("Unsupported Cast run manifest schema; expected foundry-cast-run-manifest/1.")
    status = str(data.get("status", "")).strip().lower()
    if status != "cast analysis completed":
        raise ValueError(f"Manifest does not record a completed Cast analysis (status={data.get('status')!r}).")
    raw_files = data.get("h3d_result_files")
    if not isinstance(raw_files, list) or not raw_files:
        raise ValueError("Manifest contains no H3D result paths. Check Cast's H3D output preference and rerun.")
    try:
        declared_count = int(data["h3d_files_found"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Manifest is missing a valid h3d_files_found count.") from exc
    if declared_count != len(raw_files):
        raise ValueError(
            f"Manifest H3D count does not match its path list ({declared_count} versus {len(raw_files)}).")

    details_by_path: dict[str, int] = {}
    raw_details = data.get("h3d_result_file_details", [])
    if isinstance(raw_details, list):
        for item in raw_details:
            if not isinstance(item, dict) or not item.get("path"):
                raise ValueError("Manifest contains a malformed H3D inventory detail.")
            try:
                size = int(item["size_bytes"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"Manifest has no usable H3D size for {item.get('path')!r}.") from exc
            if size <= 0:
                raise ValueError(f"Manifest records a non-positive H3D size for {item['path']!r}.")
            details_by_path[str(item["path"])] = size
    if len(details_by_path) != len(raw_files):
        raise ValueError("Manifest H3D detail records are missing, duplicated, or do not match the result path list.")

    entries: list[CastH3DManifestEntry] = []
    seen: set[str] = set()
    for raw_path in raw_files:
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ValueError("Manifest contains an empty or non-text H3D path.")
        candidate = Path(raw_path).expanduser()
        if not candidate.is_absolute():
            candidate = manifest_path.parent / candidate
        candidate = candidate.resolve()
        key = str(candidate).casefold()
        if key in seen:
            raise ValueError(f"Manifest repeats H3D result path {candidate}.")
        seen.add(key)
        if candidate.suffix.lower() != ".h3d":
            raise ValueError(f"Manifest result path does not have an .h3d extension: {candidate}")
        if not candidate.is_file():
            raise ValueError(f"H3D file listed in the manifest is missing: {candidate}")
        size_now = candidate.stat().st_size
        size_recorded = details_by_path.get(str(raw_path))
        if size_recorded is None:
            raise ValueError(f"Manifest has no size record for listed H3D result {candidate}.")
        if size_now != size_recorded:
            raise ValueError(
                f"H3D inventory changed since the manifest was written: {candidate} "
                f"(recorded {size_recorded} bytes; now {size_now}).")
        entries.append(CastH3DManifestEntry(candidate, size_now, size_recorded))

    raw_model = data.get("model_path")
    model_path = Path(raw_model).expanduser() if isinstance(raw_model, str) and raw_model.strip() else None
    if model_path is not None and not model_path.is_absolute():
        model_path = manifest_path.parent / model_path
    if model_path is not None:
        model_path = model_path.resolve()
    raw_run_folder = data.get("run_folder")
    run_folder = Path(raw_run_folder).expanduser() if isinstance(raw_run_folder, str) and raw_run_folder.strip() else manifest_path.parent
    if not run_folder.is_absolute():
        run_folder = manifest_path.parent / run_folder
    return CastRunManifest(
        manifest_path=manifest_path,
        run_folder=run_folder.resolve(),
        model_path=model_path,
        created_utc=str(data.get("created_utc", "")),
        h3d_files=tuple(entries),
    )


def summarize_regions(
    data: CastTemperatureData,
    *,
    region_by_entity: dict[str, str] | None = None,
    weights_by_entity: dict[str, float] | None = None,
) -> list[RegionTemperature]:
    """Aggregate node histories by region and timestamp.

    Weights must be provided by the user or a mesh extractor (for example,
    nodal volume weights). Without them, the result is an arithmetic node mean,
    explicitly labelled as such and unsuitable as a volume integral.
    """
    region_by_entity = region_by_entity or {}
    weights_by_entity = weights_by_entity or {}
    buckets: dict[tuple[str, float], list[tuple[float, float]]] = defaultdict(list)
    weighted = bool(weights_by_entity)
    for sample in data.samples:
        region = sample.region or region_by_entity.get(sample.entity_id) or sample.component or "Unassigned"
        weight = weights_by_entity.get(sample.entity_id, 1.0)
        if weight <= 0:
            raise ValueError(f"Weight for entity {sample.entity_id!r} must be positive.")
        buckets[(region, sample.time_s)].append((sample.temperature_c, weight))
    output = []
    for (region, time_s), pairs in sorted(buckets.items()):
        total_weight = sum(weight for _, weight in pairs)
        value = sum(temp * weight for temp, weight in pairs) / total_weight
        output.append(RegionTemperature(region, time_s, value, len(pairs), "user/mesh weighted" if weighted else "arithmetic node mean"))
    return output


def write_cast_2025_api_script(model_path: str | Path, destination: str | Path) -> Path:
    """Write a script to run inside Inspire Cast 2025.1's Python window.

    The documented API launches thermal analysis and returns a working folder;
    the script deliberately leaves result-field extraction to the supported
    postprocessor route because the Cast API documentation does not promise
    whole-field access.
    """
    # Serialize as a Python literal so quotes, backslashes and non-ASCII path
    # characters cannot break the script generated for the user's machine.
    model = repr(str(Path(model_path).resolve()))
    content = f'''# Run inside the Inspire Cast 2025.1 Python window.
# Before running, enable Preferences > Inspire Cast > Analysis >
# "Write .h3d for Physics AI" if full-part H3D results are needed.
from hwx import inspire
import cast
import json
import os
import platform
import sys
from datetime import datetime, timezone

model_path = {model}
inspire.openFile(model_path)
analysis_data = cast.analysis.AnalysisDataBuilder.buildFromModel()
# Full pour-history capture requires the filling stage. Keep solidification
# enabled as the following thermal stage, and fail clearly if this Cast API
# build does not expose the documented stage selector name.
active_stages = cast.analysis.ActiveStages
stage_names = [name for name in dir(active_stages) if not name.startswith("_")]
filling_stage_name = next((name for name in ("FILLING", "FILLING_ANALYSIS")
                           if getattr(active_stages, name, None) is not None), None)
if filling_stage_name is None:
    filling_candidates = [name for name in stage_names if "FILL" in name.upper()]
    raise RuntimeError(
        "This Inspire Cast API does not expose ActiveStages.FILLING or "
        "ActiveStages.FILLING_ANALYSIS. Available filling-like stage names: "
        + (", ".join(filling_candidates) if filling_candidates else "none")
        + ". Inspect this installed API before changing the stage mapping; no run was started."
    )
required_stage_names = ("MESHING", filling_stage_name, "SOLIDIFICATION")
missing_stages = [name for name in required_stage_names
                  if getattr(active_stages, name, None) is None]
if missing_stages:
    raise RuntimeError("This Inspire Cast API is missing required stages: " + ", ".join(missing_stages))
requested_stage_names = list(required_stage_names)
analysis_data.stages = cast.analysis.ActiveStages.createFromList([
    getattr(active_stages, name) for name in requested_stage_names
])
components_data = cast.analysis.ComponentsDataBuilder.buildFromModel()
analysis = cast.analysis.AMSParallelAnalysis(analysis_data, components_data)

def _write_foundry_manifest(synthesis):
    try:
        working_dir = synthesis.workingDir
        if callable(working_dir):
            working_dir = working_dir()
        run_dir = os.path.abspath(os.fspath(working_dir))
    except Exception as exc:
        print("Cast run succeeded but its working folder could not be read:", exc)
        return
    h3d_dir = os.path.join(run_dir, "asciiandfem_results")
    model_info = {{"path": os.path.abspath(model_path)}}
    try:
        model_stat = os.stat(model_path)
        model_info.update({{"size_bytes": model_stat.st_size,
                           "modified_time_epoch_s": model_stat.st_mtime}})
    except OSError as exc:
        model_info["stat_error"] = str(exc)
    h3d_files = []
    if os.path.isdir(h3d_dir):
        for root, _dirs, files in os.walk(h3d_dir):
            h3d_files.extend(os.path.abspath(os.path.join(root, name))
                             for name in files if name.lower().endswith(".h3d"))
    h3d_files.sort()
    h3d_details = []
    for path in h3d_files:
        try:
            h3d_details.append({{"path": path, "size_bytes": os.path.getsize(path)}})
        except OSError as exc:
            h3d_details.append({{"path": path, "size_bytes": None,
                                "inventory_error": str(exc)}})
    manifest = {{
        "manifest_schema": "foundry-cast-run-manifest/1",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "status": "Cast analysis completed",
        "integration": {{
            "application": "Inspire Cast",
            "api_route": "2025.1 in-application Python API",
            "cast_module_version": str(getattr(cast, "__version__", "not exposed by module")),
            "inspire_module_version": str(getattr(inspire, "__version__", "not exposed by module")),
            "python_version": sys.version,
            "platform": platform.platform(),
            "requested_stages": requested_stage_names,
            "h3d_preference": "user-managed; not queryable by this script",
        }},
        "model": model_info,
        "model_path": os.path.abspath(model_path),
        "run_folder": run_dir,
        "h3d_results_folder": h3d_dir,
        "h3d_result_files": h3d_files,
        "h3d_result_file_details": h3d_details,
        "h3d_files_found": len(h3d_files),
        "h3d_discovery": ("H3D files discovered; inspect each in HyperView and verify part, result type, units, frames, and node coverage."
                          if h3d_files else
                          "No H3D files found. Confirm the Write .h3d for Physics AI preference was enabled before the run."),
        "limitation": "This manifest records run provenance and inventories output files only. It does not verify that HyperView can read them or validate result values, units, field coverage, or physical correctness."
    }}
    manifest_path = os.path.join(run_dir, "foundry_cast_run_manifest.json")
    partial_path = manifest_path + ".partial"
    try:
        with open(partial_path, "w", encoding="utf-8") as stream:
            json.dump(manifest, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(partial_path, manifest_path)
        print("Cast results folder:", run_dir)
        print("Foundry run manifest:", manifest_path)
        print("H3D result files found:", len(h3d_files))
    except OSError as exc:
        try:
            if os.path.exists(partial_path):
                os.remove(partial_path)
        except OSError:
            pass
        print("Cast run succeeded but the Foundry manifest could not be written:", exc)

analysis.onAnalysisSucceed.connect(_write_foundry_manifest)
analysis.onUpdateProgress.connect(lambda synthesis: print(synthesis.currentStage, synthesis.progress, "%"))
analysis.validate()
analysis.runAsync()
'''
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def write_hyperview_temperature_export_script(
    model_path: str | Path,
    result_path: str | Path,
    destination: str | Path,
    *,
    data_type: str = "Temperature",
    data_component: str = "Mag",
) -> Path:
    """Generate an experimental HyperView 2025+ nodal contour export script.

    The script uses the documented HyperView Python Results API. Whether a
    particular Inspire Cast deck/result pair is supported by HyperView still
    must be confirmed with a real run. Simulation labels are retained verbatim
    and are never silently treated as seconds.
    """
    normalized_data_type = str(data_type).strip().casefold()
    if normalized_data_type not in {"temperature", "mold temperature"}:
        raise ValueError(
            "This exporter only accepts the thermal result types 'Temperature' or 'Mold Temperature'."
        )
    data_type = "Mold Temperature" if normalized_data_type == "mold temperature" else "Temperature"
    model = Path(model_path).resolve().as_posix()
    result = Path(result_path).resolve().as_posix()
    output_dir = (Path(destination).resolve().parent / "hyperview_temperature_export").as_posix()
    params = json.dumps({
        "model": model, "result": result, "output_dir": output_dir,
        "data_type": data_type, "data_component": data_component,
    }, ensure_ascii=False)
    content = '''# Experimental Inspire Cast result export via HyperView 2025+ Python API.
# Run this script from the HyperView Python window. Inspect the generated CSV
# before using it. `simulation_label` is kept as reported by HyperView; it is
# not assumed to be seconds. This script does not establish Cast compatibility.
import csv
import json
import math
import os
import traceback

import hw
import hw.hv as hv

CFG = json.loads(r''' + repr(params) + ''')

def flatten(value):
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            out.extend(flatten(item))
        return out
    return [value]

def metadata_text(value):
    text = str(value).strip()
    return "" if text.lower() in ("none", "nan", "<none>") else text

def main():
    os.makedirs(CFG["output_dir"], exist_ok=True)
    session = hw.Session()
    session.new()
    window = session.get(hw.Window)
    window.type = "animation"
    window.addModelAndResult(model=CFG["model"], result=CFG["result"])

    result = session.get(hv.Result)
    model = session.get(hv.Model)
    definition = hv.ResultDefinitionScalar(
        dataType=CFG["data_type"], dataComponent=CFG["data_component"])
    result.plot(definition)
    query = hv.QueryResultsTool(model=model)
    node_collection = hv.Collection(hv.Node, model=model, populate=True)
    query.collection = node_collection
    query.setDataSourceQuery([
        ["node", "id"], ["contour", "value"], ["node", "coordinates"],
        ["component", "id"], ["component", "pool"], ["component", "name"]])

    subcase_ids = result.getSubcaseIds()
    if not subcase_ids:
        raise RuntimeError("No result subcases were found in the loaded result file.")
    subcase_labels = result.getSubcaseLabels()
    csv_path = os.path.join(CFG["output_dir"], "hyperview_temperature_raw.csv")
    partial_path = csv_path + ".partial"
    simulation_count = 0
    try:
        with open(partial_path, "w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["result_type", "subcase_id", "subcase_label_raw", "simulation_id",
                             "simulation_label_raw", "node_id", "contour_value_raw",
                             "x_raw", "y_raw", "z_raw", "component_id_raw",
                             "component_pool_raw", "component_name_raw"])
            animation = hw.AnimationTool()
            reference_node_ids = None
            reference_node_coordinates = None
            for subcase_index, subcase_id in enumerate(subcase_ids):
                result.subcase = subcase_id
                simulation_ids = result.getSimulationIds(subcase_id)
                if not simulation_ids:
                    raise RuntimeError("No simulation steps found for subcase %r" % subcase_id)
                subcase_label = (subcase_labels[subcase_index]
                                 if subcase_index < len(subcase_labels) else "")
                for sim_id in simulation_ids:
                    result.loadAnimation(subcase=subcase_id, frame=sim_id)
                    animation.currentFrame = sim_id
                    window.draw()
                    label = result.getSimulationLabel(subcase_id, sim_id)
                    data = query.query()
                    rows = data.tolist() if hasattr(data, "tolist") else list(data)
                    written = 0
                    frame_node_ids = set()
                    frame_node_coordinates = {}
                    for row in rows:
                        values = flatten(row)
                        if len(values) != 8:
                            raise RuntimeError(
                                "Unexpected query row shape after requesting node ID, contour value, coordinates, "
                                "and component ID/pool/name at subcase %r, simulation %r: %r. "
                                "Do not use this partial export; inspect QueryResultsTool "
                                "output and adapt the field mapping." % (subcase_id, sim_id, values))
                        node_id = str(values[0])
                        component_id, component_pool, component_name = (metadata_text(value) for value in values[5:8])
                        values[5:8] = [component_id, component_pool, component_name]
                        node_key = "|".join((component_pool, component_id, component_name, node_id))
                        if node_key in frame_node_ids:
                            raise RuntimeError("Duplicate component/node identity %r at subcase %r, simulation %r" %
                                               (node_key, subcase_id, sim_id))
                        frame_node_ids.add(node_key)
                        try:
                            coordinates = tuple(float(values[index]) for index in (2, 3, 4))
                        except (TypeError, ValueError):
                            raise RuntimeError(
                                "Non-numeric node coordinates at subcase %r, simulation %r, node %r: %r" %
                                (subcase_id, sim_id, node_id, values[2:5]))
                        if not all(math.isfinite(value) for value in coordinates):
                            raise RuntimeError(
                                "Non-finite node coordinates at subcase %r, simulation %r, node %r" %
                                (subcase_id, sim_id, node_id))
                        frame_node_coordinates[node_key] = coordinates
                        writer.writerow([CFG["data_type"], subcase_id, subcase_label, sim_id, label] + values)
                        written += 1
                    if written != node_collection.getSize():
                        raise RuntimeError(
                            "Queried %d rows but the loaded model contains %d nodes at subcase %r, simulation %r. "
                            "Do not use this incomplete export." %
                            (written, node_collection.getSize(), subcase_id, sim_id))
                    if len(frame_node_ids) != node_collection.getSize():
                        raise RuntimeError("Node/part identities are not unique and complete at subcase %r, simulation %r" %
                                           (subcase_id, sim_id))
                    if reference_node_ids is None:
                        reference_node_ids = frame_node_ids
                        reference_node_coordinates = frame_node_coordinates
                    elif frame_node_ids != reference_node_ids:
                        raise RuntimeError("Node/part coverage changed at subcase %r, simulation %r; export stopped." %
                                           (subcase_id, sim_id))
                    else:
                        for node_id, coordinates in frame_node_coordinates.items():
                            reference = reference_node_coordinates[node_id]
                            if any(not math.isclose(value, baseline, rel_tol=1e-10, abs_tol=1e-12)
                                   for value, baseline in zip(coordinates, reference)):
                                raise RuntimeError(
                                    "Node coordinates changed at subcase %r, simulation %r, node %r: %r versus %r" %
                                    (subcase_id, sim_id, node_id, coordinates, reference))
                    simulation_count += 1
                    print("Subcase", subcase_id, repr(subcase_label), "simulation", sim_id,
                          "label", repr(label), "nodes", written)
        os.replace(partial_path, csv_path)
    except Exception:
        if os.path.exists(partial_path):
            os.remove(partial_path)
        raise

    info_path = os.path.join(CFG["output_dir"], "hyperview_export_info.txt")
    with open(info_path, "w", encoding="utf-8") as stream:
        stream.write("HyperView API export; compatibility with this Cast result is unverified." + chr(10))
        stream.write("Result type: %s" % CFG["data_type"] + chr(10))
        stream.write("Component: %s" % CFG["data_component"] + chr(10))
        stream.write("Subcase IDs: %r" % list(subcase_ids) + chr(10))
        stream.write("Subcase labels: %r" % list(subcase_labels) + chr(10))
        stream.write("Simulation frames exported: %r" % simulation_count + chr(10))
        stream.write("Nodes per frame: %r" % node_collection.getSize() + chr(10))
        stream.write("Data source info: %r" % query.getDataSourceInfo() + chr(10))
        stream.write("Data source query: %r" % query.getDataSourceQuery() + chr(10))
        stream.write("Time unit: NOT MAPPED; simulation labels are raw HyperView labels." + chr(10))
    print("Wrote", csv_path)
    print("Wrote", info_path)

try:
    main()
except Exception:
    traceback.print_exc()
    print("Export failed. Do not use partial output; check result compatibility, "
          "result type/component, API version, and the diagnostic above.")
'''
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def write_hyperview_2024_tcl_temperature_export_script(
    destination: str | Path, *, data_type: str = "Mold Temperature"
) -> Path:
    """Write a HyperView 2024.1 Tcl exporter for the active subcase's full nodal temperature history.

    HyperView must already have the Cast H3D loaded, with the desired
    time-dependent subcase active. The script uses the documented Tcl Query
    Control interface. It records the subcase's available result types and
    components, then exports the selected nodal thermal result at every
    available simulation index for all nodes in the active model. Cast/H3D
    compatibility still requires a real result file to verify.
    """
    normalized_data_type = str(data_type).strip().casefold()
    if normalized_data_type not in {"temperature", "mold temperature"}:
        raise ValueError("Choose either 'Mold Temperature' or 'Temperature'.")
    requested_data_type = "Mold Temperature" if normalized_data_type == "mold temperature" else "Temperature"
    content = r'''# Inspire Cast 2024.1 -> HyperView 2024.1 full-field temperature export.
# Run after loading the Cast H3D in HyperView and selecting the desired
# time-dependent subcase. In the HyperView Tcl command window, run:
#   source {this_script_path}
# Outputs are written beside this script:
#   hyperview_cast_temperature_raw.csv
#   hyperview_cast_result_inventory.txt
# This exports one nodal thermal result only. It does not extract every result field,
# prove that the H3D includes the expected Cast domain, or assign physical units.

proc __foundry_csv_cell {value} {
    set text [string map [list "\"" "\"\""] $value]
    return "\"$text\""
}

proc __foundry_main {} {
    hwi OpenStack
    set rc [catch {
        hwi GetActiveClientHandle client
        client GetModelHandle model [client GetActiveModel]
        model GetResultCtrlHandle result
        model GetQueryCtrlHandle query

        set subcase_id [result GetCurrentSubcase]
        if {$subcase_id <= 0} {
            error "No active result subcase. Load the Cast H3D and select a time-dependent subcase first."
        }
        result GetSubcaseHandle subcase $subcase_id
        set subcase_label [result GetSubcaseLabel $subcase_id]
        set simulation_labels [subcase GetSimulationList]
        if {[llength $simulation_labels] == 0} {
            error "The active subcase has no simulation frames to export."
        }

        set datatypes [subcase GetDataTypeList]
        set requested_data_type "''' + requested_data_type + r'''"
        set temperature_index [lsearch -exact $datatypes $requested_data_type]
        if {$temperature_index < 0} {
            error "$requested_data_type is not available in the active subcase. Available result types: $datatypes. Choose a result that is bound to nodes for this exporter."
        }
        set temperature_type [lindex $datatypes $temperature_index]
        set data_binding [subcase GetDataTypeBinding $temperature_type]
        if {$data_binding ne "node"} {
            error "$temperature_type is bound to '$data_binding', not nodes. The current Foundry exporter needs nodal temperatures for surface mapping and will not silently export a different entity type."
        }
        set output_dir [file dirname [file normalize [info script]]]
        set csv_path [file join $output_dir "hyperview_cast_temperature_raw.csv"]
        set partial_path "$csv_path.partial"
        set inventory_path [file join $output_dir "hyperview_cast_result_inventory.txt"]

        set inv [open $inventory_path "w"]
        puts $inv "HyperView 2024.1 result inventory for active Cast H3D model"
        puts $inv "Active subcase ID: $subcase_id"
        puts $inv "Active subcase label: $subcase_label"
        puts $inv "Requested thermal result: $temperature_type"
        puts $inv "Result binding: $data_binding"
        puts $inv "Simulation frame count: [llength $simulation_labels]"
        puts $inv "Available result types and components in the active subcase:"
        foreach datatype $datatypes {
            set components [result GetDataComponentList $subcase_id $datatype]
            puts $inv "  $datatype : $components"
        }
        puts $inv "Exported full field: $temperature_type / result.value / all selected model nodes"
        puts $inv "Temperature and coordinate units are the raw units reported by the loaded H3D; set them explicitly when importing."
        close $inv

        set selection_id [model AddSelectionSet node]
        model GetSelectionSetHandle nodes $selection_id
        nodes Add all
        query SetSelectionSet [nodes GetID]
        query SetRemoveDuplicates true
        query SetDataSourceProperty result datatype $temperature_type
        query SetQuery "node.id node.pool node.coords component.id component.pool component.name result.value"

        set out [open $partial_path "w"]
        fconfigure $out -encoding utf-8 -translation lf
        puts $out "result_type,subcase_id,subcase_label_raw,simulation_id,simulation_label_raw,node_id,contour_value_raw,x_raw,y_raw,z_raw,node_pool_raw,component_id_raw,component_pool_raw,component_name_raw"
        set reference_keys {}
        set reference_coordinates [dict create]
        set expected_count -1
        set initial_simulation [subcase GetCurrentSimulation]

        for {set sim_index 0} {$sim_index < [llength $simulation_labels]} {incr sim_index} {
            result SetCurrentSimulation $sim_index
            set simulation_label [subcase GetSimulationLabel $sim_index]
            query GetIteratorHandle iterator
            set frame_keys [dict create]
            set frame_count 0
            for {iterator First} {[iterator Valid]} {iterator Next} {
                set values [iterator GetDataList]
                set value_count [llength $values]
                if {$value_count == 7} {
                    set node_id [lindex $values 0]
                    set node_pool [lindex $values 1]
                    set coords [lindex $values 2]
                    if {[llength $coords] != 3} { error "Unexpected node.coords shape at simulation $sim_index: $values" }
                    lassign $coords x y z
                    set component_id [lindex $values 3]
                    set component_pool [lindex $values 4]
                    set component_name [lindex $values 5]
                    set temperature [lindex $values 6]
                } elseif {$value_count == 9} {
                    # Some Query Control builds flatten node.coords into X/Y/Z values.
                    set node_id [lindex $values 0]
                    set node_pool [lindex $values 1]
                    lassign [lrange $values 2 4] x y z
                    set component_id [lindex $values 5]
                    set component_pool [lindex $values 6]
                    set component_name [lindex $values 7]
                    set temperature [lindex $values 8]
                } else {
                    error "Unexpected Query Control row length ($value_count) at simulation $sim_index: $values"
                }
                set key "$node_pool|$component_pool|$component_id|$node_id"
                if {[dict exists $frame_keys $key]} { error "Duplicate node/component identity at simulation $sim_index: $key" }
                dict set frame_keys $key 1
                set coords_now [list $x $y $z]
                if {$sim_index == 0} {
                    dict set reference_coordinates $key $coords_now
                } elseif {![dict exists $reference_coordinates $key]} {
                    error "Node/component coverage changed at simulation $sim_index: new identity $key"
                } else {
                    set coords_ref [dict get $reference_coordinates $key]
                    foreach a $coords_now b $coords_ref {
                        if {![string is double -strict $a] || ![string is double -strict $b] || abs(double($a)-double($b)) > 1.0e-9} {
                            error "Node coordinates changed at simulation $sim_index for $key"
                        }
                    }
                }
                if {![string is double -strict $temperature]} {
                    error "Non-numeric temperature at simulation $sim_index for node/component $key: $temperature"
                }
                foreach coordinate [list $x $y $z] {
                    if {![string is double -strict $coordinate]} {
                        error "Non-numeric nodal coordinate at simulation $sim_index for node/component $key: $coords_now"
                    }
                }
                set fields [list $temperature_type $subcase_id $subcase_label $sim_index $simulation_label $node_id $temperature $x $y $z $node_pool $component_id $component_pool $component_name]
                set quoted {}
                foreach field $fields { lappend quoted [__foundry_csv_cell $field] }
                puts $out [join $quoted ","]
                incr frame_count
            }
            iterator ReleaseHandle
            if {$sim_index == 0} {
                set expected_count $frame_count
                set reference_keys $frame_keys
            } else {
                if {$frame_count != $expected_count || [dict size $frame_keys] != [dict size $reference_keys]} {
                    error "Nodal coverage count changed at simulation $sim_index ($frame_count versus $expected_count)."
                }
                foreach key [dict keys $reference_keys] {
                    if {![dict exists $frame_keys $key]} { error "Node/component coverage changed at simulation $sim_index: missing $key" }
                }
            }
            puts "Exported subcase $subcase_id, simulation $sim_index ([lindex $simulation_labels $sim_index]): $frame_count node rows"
        }
        result SetCurrentSimulation $initial_simulation
        close $out
        file rename -force $partial_path $csv_path
        puts "$temperature_type CSV: $csv_path"
        puts "Result inventory: $inventory_path"
    } message options]
    if {$rc} {
        catch {close $out}
        catch {file delete -force $partial_path}
        catch {hwi CloseStack}
        return -options $options $message
    }
    hwi CloseStack
}

if {[catch {__foundry_main} message options]} {
    puts stderr "Foundry Cast export failed: $message"
    if {[dict exists $options -errorinfo]} { puts stderr [dict get $options -errorinfo] }
}
'''
    target = Path(destination).expanduser().resolve()
    if target.suffix.lower() != ".tcl":
        target = target.with_suffix(".tcl")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target
