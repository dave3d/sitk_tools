#! /usr/bin/env python
# /// script
# dependencies = [
#   "vtk",
#   "SimpleITK",
#   "SimpleITKUtilities",
# ]
# ///

"""Split a 3D image into a grid of .vti pieces and a matching .pvti master."""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
import os
from pathlib import Path
import xml.etree.ElementTree as ET

import SimpleITK as sitk
from SimpleITK.utilities import vtk as sitk_vtk
import vtk


@dataclass(frozen=True)
class ImageGeometry:
    """Metadata needed to describe the source image in a PVTI header."""

    global_extent: list[int]
    origin: list[float]
    spacing: list[float]
    point_data: object
    cell_data: object


@dataclass(frozen=True)
class SplitOptions:
    """Grid and parallelism options used by split_vti."""

    nx: int
    ny: int
    nz: int
    jobs: int = 1

    def validate(self) -> None:
        """Validate split and parallelism settings."""
        if self.nx <= 0 or self.ny <= 0 or self.nz <= 0:
            raise ValueError("nx, ny, and nz must all be positive integers.")
        if self.jobs <= 0:
            raise ValueError("jobs must be a positive integer.")


def calculate_splits(min_val: int, max_val: int, num_splits: int) -> list[tuple[int, int]]:
    """Split an extent axis into contiguous inclusive intervals.

    VTK image extents are point-index extents, so the number of cells along an
    axis is max_val - min_val.
    """
    if num_splits <= 0:
        raise ValueError(f"num_splits must be positive, got {num_splits}")

    total_cells = max_val - min_val
    if total_cells <= 0:
        raise ValueError(
            f"Invalid extent axis [{min_val}, {max_val}]; expected max_val > min_val"
        )

    if num_splits > total_cells:
        raise ValueError(
            f"Cannot split {total_cells} cells into {num_splits} parts along one axis; "
            "each part must contain at least one cell."
        )

    base_size = total_cells // num_splits
    remainder = total_cells % num_splits

    intervals: list[tuple[int, int]] = []
    current_start = min_val

    for i in range(num_splits):
        current_size = base_size + (1 if i < remainder else 0)
        current_end = current_start + current_size
        intervals.append((current_start, current_end))
        current_start = current_end

    return intervals


def _xml_type_name(vtk_type_name: str) -> str:
    """Convert a VTK data-type string into the XML type name used by .pvti."""
    normalized = vtk_type_name.strip().lower()
    mapping = {
        "bit": "Bit",
        "unsigned char": "UInt8",
        "signed char": "Int8",
        "char": "Int8",
        "unsigned short": "UInt16",
        "short": "Int16",
        "unsigned int": "UInt32",
        "int": "Int32",
        "unsigned long": "UInt64",
        "long": "Int64",
        "unsigned long long": "UInt64",
        "long long": "Int64",
        "float": "Float32",
        "double": "Float64",
        "id type": "Int64",
        "vtk id type": "Int64",
    }
    return mapping.get(normalized, vtk_type_name)


def _array_metadata(array) -> dict[str, str]:
    """Return XML-friendly metadata for a VTK data array."""
    name = array.GetName() if array.GetName() else "Array"
    type_name = _xml_type_name(array.GetDataTypeAsString())
    metadata = {"type": type_name, "Name": name}
    if array.GetNumberOfComponents() > 1:
        metadata["NumberOfComponents"] = str(array.GetNumberOfComponents())
    return metadata


def _ensure_named_arrays(data_obj, prefix: str) -> None:
    """Assign deterministic names to unnamed arrays for PVTI/Piece consistency."""
    existing_names = {
        data_obj.GetArray(i).GetName()
        for i in range(data_obj.GetNumberOfArrays())
        if data_obj.GetArray(i) is not None and data_obj.GetArray(i).GetName()
    }

    for idx in range(data_obj.GetNumberOfArrays()):
        array = data_obj.GetArray(idx)
        if array is None:
            continue

        name = array.GetName()
        if name:
            continue

        candidate = f"{prefix}_{idx}"
        suffix = 1
        while candidate in existing_names:
            candidate = f"{prefix}_{idx}_{suffix}"
            suffix += 1

        array.SetName(candidate)
        existing_names.add(candidate)


def _normalize_array_names(source_data) -> None:
    """Ensure source point/cell arrays are named before writing pieces and PVTI."""
    _ensure_named_arrays(source_data.GetPointData(), "PointArray")
    _ensure_named_arrays(source_data.GetCellData(), "CellArray")


def _build_data_section(parent, data_obj, section_tag: str) -> None:
    """Populate a PPointData/PCellData section with array descriptors."""
    section = ET.SubElement(parent, section_tag)
    arrays = data_obj.GetNumberOfArrays()
    for idx in range(arrays):
        array = data_obj.GetArray(idx)
        if array is None:
            continue
        ET.SubElement(section, "PDataArray", _array_metadata(array))


def write_pvti_header(
    pvti_filename: str,
    geometry: ImageGeometry,
    piece_extents: list[list[int]],
    base_name: str,
) -> None:
    """Create the master .pvti file that references each .vti piece."""
    root = ET.Element(
        "VTKFile",
        {
            "type": "PImageData",
            "version": "0.1",
            "byte_order": "LittleEndian",
            "header_type": "UInt64",
        },
    )

    p_image = ET.SubElement(
        root,
        "PImageData",
        {
            "WholeExtent": " ".join(map(str, geometry.global_extent)),
            "Origin": " ".join(map(str, geometry.origin)),
            "Spacing": " ".join(map(str, geometry.spacing)),
            "GhostLevel": "0",
        },
    )

    _build_data_section(p_image, geometry.point_data, "PPointData")
    _build_data_section(p_image, geometry.cell_data, "PCellData")

    for i, extent in enumerate(piece_extents):
        ET.SubElement(
            p_image,
            "Piece",
            {
                "Extent": " ".join(map(str, extent)),
                "Source": f"{base_name}_{i}.vti",
            },
        )

    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    tree.write(pvti_filename, encoding="utf-8", xml_declaration=True)


def _validate_source_data(source_data, input_file: str) -> None:
    if source_data is None:
        raise RuntimeError(f"Failed to read input image: {input_file}")

    if source_data.GetDataDimension() != 3:
        raise ValueError("This script expects a 3D vtkImageData dataset.")

    extent = source_data.GetExtent()
    if extent[1] <= extent[0] or extent[3] <= extent[2] or extent[5] <= extent[4]:
        raise ValueError(f"Invalid image extent: {extent}")


def _set_reader_filename(reader, input_file: str) -> bool:
    """Set the input file path on a VTK reader, handling API differences."""
    set_file_name = getattr(reader, "SetFileName", None)
    if callable(set_file_name):
        set_file_name(input_file)
        return True

    set_file_names = getattr(reader, "SetFileNames", None)
    if callable(set_file_names):
        string_array = vtk.vtkStringArray()
        string_array.InsertNextValue(input_file)
        set_file_names(string_array)
        return True

    return False


def _build_dicom_directory_reader(input_file: str):
    """Create a DICOM directory reader when available."""
    dicom_reader = getattr(vtk, "vtkDICOMImageReader", None)
    if dicom_reader is None:
        raise ValueError(
            "Input is a directory, but vtkDICOMImageReader is not available "
            "in this VTK build."
        )

    reader = dicom_reader()
    reader.SetDirectoryName(input_file)
    return reader


def _preferred_reader_name(input_path: Path) -> str | None:
    """Return preferred reader class name for a known file extension."""
    lower_name = input_path.name.lower()
    direct_reader_map = {
        ".vti": "vtkXMLImageDataReader",
        ".pvti": "vtkXMLPImageDataReader",
        ".mha": "vtkMetaImageReader",
        ".mhd": "vtkMetaImageReader",
        ".nrrd": "vtkNrrdReader",
        ".vtk": "vtkStructuredPointsReader",
    }
    if lower_name.endswith(".nii") or lower_name.endswith(".nii.gz"):
        return "vtkNIFTIImageReader"
    return direct_reader_map.get(input_path.suffix.lower())


def _build_named_reader(reader_name: str, input_file: str):
    """Instantiate and configure a named reader class if it can read input."""
    reader_cls = getattr(vtk, reader_name, None)
    if reader_cls is None:
        return None

    reader = reader_cls()
    if not _set_reader_filename(reader, input_file):
        return None

    can_read_file = getattr(reader, "CanReadFile", None)
    if callable(can_read_file) and can_read_file(input_file) == 0:
        return None

    return reader


def _build_image_reader(input_file: str):
    """Create a reader for any 3D image format supported by this VTK build."""
    if os.path.isdir(input_file):
        return _build_dicom_directory_reader(input_file)

    preferred_name = _preferred_reader_name(Path(input_file))
    if preferred_name is not None:
        preferred_reader = _build_named_reader(preferred_name, input_file)
        if preferred_reader is not None:
            return preferred_reader

    factory = vtk.vtkImageReader2Factory()
    reader = factory.CreateImageReader2(input_file)
    if reader is not None:
        if not _set_reader_filename(reader, input_file):
            raise RuntimeError(
                f"Factory reader {reader.GetClassName()} does not support file input."
            )
        return reader

    # Fallback readers for formats not always exposed via vtkImageReader2Factory.
    fallback_reader_names = [
        "vtkXMLImageDataReader",
        "vtkMetaImageReader",
        "vtkNIFTIImageReader",
        "vtkNrrdReader",
        "vtkStructuredPointsReader",
    ]

    for reader_name in fallback_reader_names:
        candidate = _build_named_reader(reader_name, input_file)
        if candidate is not None:
            return candidate

    raise ValueError(
        "Could not determine a VTK reader for input file. "
        "Use a 3D image format supported by your VTK build "
        "(for example: .vti, .mhd/.mha, .nii/.nii.gz, .nrrd, .vtk), "
        "or pass a directory containing a DICOM series."
    )


_VTK_NATIVE_EXTENSIONS = {".vti", ".vtk", ".pvti"}


def _is_vtk_native_input(input_file: str) -> bool:
    """Return True when input should be read through VTK readers."""
    path = Path(input_file)
    suffixes = [s.lower() for s in path.suffixes]
    if not suffixes:
        return False

    return suffixes[-1] in _VTK_NATIVE_EXTENSIONS

def _extract_subvolume(source_data, extent: list[int]):
    """Extract an extent from vtkImageData and keep global extent coordinates."""
    extract = vtk.vtkExtractVOI()
    extract.SetInputData(source_data)
    extract.SetVOI(extent)
    extract.Update()

    change_info = vtk.vtkImageChangeInformation()
    change_info.SetInputConnection(extract.GetOutputPort())
    change_info.SetOutputExtentStart(extent[0], extent[2], extent[4])
    change_info.Update()
    return change_info.GetOutput()


def _set_extent_start(source_data, extent_start: tuple[int, int, int]):
    """Shift output extent start while preserving voxel values and spacing."""
    change_info = vtk.vtkImageChangeInformation()
    change_info.SetInputData(source_data)
    change_info.SetOutputExtentStart(*extent_start)
    change_info.Update()
    return change_info.GetOutput()


def _read_with_simpleitk(input_file: str, extent: list[int] | None = None):
    """Read non-VTK input with SimpleITK and convert to vtkImageData."""
    try:
        if os.path.isdir(input_file):
            series_ids = sitk.ImageSeriesReader.GetGDCMSeriesIDs(input_file)
            series_files = (
                sitk.ImageSeriesReader.GetGDCMSeriesFileNames(input_file, series_ids[0])
                if series_ids
                else []
            )
            if not series_files:
                raise RuntimeError(
                    f"No DICOM series files found in directory: {input_file}"
                )
            sitk_image = sitk.ReadImage(series_files)
            if extent is not None:
                index = [extent[0], extent[2], extent[4]]
                size = [
                    extent[1] - extent[0] + 1,
                    extent[3] - extent[2] + 1,
                    extent[5] - extent[4] + 1,
                ]
                sitk_image = sitk.RegionOfInterest(sitk_image, size=size, index=index)
        else:
            if extent is None:
                sitk_image = sitk.ReadImage(input_file)
            else:
                reader = sitk.ImageFileReader()
                reader.SetFileName(input_file)
                reader.ReadImageInformation()
                reader.SetExtractIndex([extent[0], extent[2], extent[4]])
                reader.SetExtractSize([
                    extent[1] - extent[0] + 1,
                    extent[3] - extent[2] + 1,
                    extent[5] - extent[4] + 1,
                ])
                sitk_image = reader.Execute()
    except RuntimeError as exc:
        raise RuntimeError(f"Failed to read input image with SimpleITK: {input_file}") from exc

    vtk_image = sitk_vtk.sitk2vtk(sitk_image)
    if extent is not None:
        return _set_extent_start(vtk_image, (extent[0], extent[2], extent[4]))
    return vtk_image


def _read_source_data(input_file: str, extent: list[int] | None = None):
    """Read input as vtkImageData, using SITK conversion for non-VTK files."""
    if _is_vtk_native_input(input_file):
        reader = _build_image_reader(input_file)
        reader.Update()
        source_data = reader.GetOutput()
        if extent is not None:
            return _extract_subvolume(source_data, extent)
        return source_data

    return _read_with_simpleitk(input_file, extent=extent)


def _extract_geometry(source_data) -> ImageGeometry:
    """Collect source image geometry and data-array metadata handles."""
    return ImageGeometry(
        global_extent=list(source_data.GetExtent()),
        origin=list(source_data.GetOrigin()),
        spacing=list(source_data.GetSpacing()),
        point_data=source_data.GetPointData(),
        cell_data=source_data.GetCellData(),
    )


def _calculate_axis_intervals(
    global_extent: list[int], nx: int, ny: int, nz: int
) -> tuple[list[tuple[int, int]], list[tuple[int, int]], list[tuple[int, int]]]:
    """Return split intervals for each image axis."""
    min_x, max_x = global_extent[0], global_extent[1]
    min_y, max_y = global_extent[2], global_extent[3]
    min_z, max_z = global_extent[4], global_extent[5]
    return (
        calculate_splits(min_x, max_x, nx),
        calculate_splits(min_y, max_y, ny),
        calculate_splits(min_z, max_z, nz),
    )


def _piece_extent_grid(
    x_intervals: list[tuple[int, int]],
    y_intervals: list[tuple[int, int]],
    z_intervals: list[tuple[int, int]],
) -> list[list[int]]:
    """Build the list of extents for each output piece."""
    extents: list[list[int]] = []
    for z_start, z_end in z_intervals:
        for y_start, y_end in y_intervals:
            for x_start, x_end in x_intervals:
                extents.append([x_start, x_end, y_start, y_end, z_start, z_end])
    return extents


def _build_piece_extents(geometry: ImageGeometry, options: SplitOptions) -> list[list[int]]:
    """Compute the full set of output extents for the requested split grid."""
    x_intervals, y_intervals, z_intervals = _calculate_axis_intervals(
        geometry.global_extent, options.nx, options.ny, options.nz
    )
    return _piece_extent_grid(x_intervals, y_intervals, z_intervals)


def _extent_dimensions(extent: list[int]) -> tuple[int, int, int]:
    """Return voxel dimensions for an inclusive VTK extent."""
    return (
        extent[1] - extent[0] + 1,
        extent[3] - extent[2] + 1,
        extent[5] - extent[4] + 1,
    )


def _write_piece(source_data, extent: list[int], piece_filename: Path) -> None:
    """Extract and write a single VTI sub-volume for the given extent."""
    extract = vtk.vtkExtractVOI()
    extract.SetInputData(source_data)
    extract.SetVOI(extent)
    extract.Update()

    change_info = vtk.vtkImageChangeInformation()
    change_info.SetInputConnection(extract.GetOutputPort())
    change_info.SetOutputExtentStart(extent[0], extent[2], extent[4])
    change_info.Update()

    vti_writer = vtk.vtkXMLImageDataWriter()
    vti_writer.SetFileName(str(piece_filename))
    vti_writer.SetInputConnection(change_info.GetOutputPort())
    if vti_writer.Write() != 1:
        raise RuntimeError(f"Failed to write piece file: {piece_filename}")


def _prepare_output(output_pvti: str) -> tuple[Path, str]:
    """Resolve output path, ensure directory exists, and derive piece basename."""
    output_path = Path(output_pvti).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    return output_path, output_path.stem


def _write_piece_grid(
    source_data,
    output_path: Path,
    base_name: str,
    piece_extents: list[list[int]],
) -> None:
    """Write all VTI piece files from precomputed extents."""
    for piece_id, extent in enumerate(piece_extents):
        piece_filename = output_path.with_name(f"{base_name}_{piece_id}.vti")
        dims = _extent_dimensions(extent)
        print(
            f"Writing piece {piece_id} extent {extent} dims {dims} "
            f"-> {piece_filename}"
        )
        _write_piece(source_data, extent, piece_filename)


def _partition_piece_jobs(
    piece_extents: list[list[int]], workers: int
) -> list[list[tuple[int, list[int]]]]:
    """Partition piece IDs/extents into batches for parallel workers."""
    total_pieces = len(piece_extents)
    batch_size = (total_pieces + workers - 1) // workers
    batches: list[list[tuple[int, list[int]]]] = []
    for start in range(0, total_pieces, batch_size):
        end = min(start + batch_size, total_pieces)
        batch = [(piece_id, piece_extents[piece_id]) for piece_id in range(start, end)]
        batches.append(batch)
    return batches


def _job_extent_bounds(jobs: list[tuple[int, list[int]]]) -> list[int]:
    """Return a bounding extent for a worker's assigned pieces."""
    mins = [10**9, 10**9, 10**9]
    maxs = [-10**9, -10**9, -10**9]
    for _, extent in jobs:
        mins[0] = min(mins[0], extent[0])
        maxs[0] = max(maxs[0], extent[1])
        mins[1] = min(mins[1], extent[2])
        maxs[1] = max(maxs[1], extent[3])
        mins[2] = min(mins[2], extent[4])
        maxs[2] = max(maxs[2], extent[5])
    return [mins[0], maxs[0], mins[1], maxs[1], mins[2], maxs[2]]


def _write_piece_batch(
    input_file: str,
    output_pvti: str,
    base_name: str,
    jobs: list[tuple[int, list[int]]],
) -> None:
    """Worker entrypoint: read input once and write a batch of piece files."""
    bounds = _job_extent_bounds(jobs)
    source_data = _read_source_data(input_file, extent=bounds)
    _normalize_array_names(source_data)
    _validate_source_data(source_data, input_file)

    output_path = Path(output_pvti).resolve()
    for piece_id, extent in jobs:
        piece_filename = output_path.with_name(f"{base_name}_{piece_id}.vti")
        dims = _extent_dimensions(extent)
        print(
            "Writing piece "
            f"{piece_id} extent {extent} dims {dims} -> {piece_filename} "
            f"(worker pid {os.getpid()})"
        )
        _write_piece(source_data, extent, piece_filename)


def _write_piece_grid_parallel(
    input_file: str,
    output_pvti: str,
    base_name: str,
    piece_extents: list[list[int]],
    jobs: int,
) -> None:
    """Write piece files in parallel using multiple processes.

    Some HPC environments can terminate worker processes abruptly (for example,
    due to memory pressure or fork/VTK runtime instability).
    """
    workers = min(jobs, len(piece_extents))
    if workers <= 1:
        return

    job_batches = _partition_piece_jobs(piece_extents, workers)
    with ProcessPoolExecutor(max_workers=workers) as executor:
        futures = [
            executor.submit(_write_piece_batch, input_file, output_pvti, base_name, batch)
            for batch in job_batches
        ]
        for future in futures:
            future.result()


def _build_geometry_for_pvti_header(
    source_geometry: ImageGeometry,
    output_path: Path,
    base_name: str,
) -> ImageGeometry:
    """Use the first written piece arrays for PVTI metadata consistency."""
    first_piece = output_path.with_name(f"{base_name}_0.vti")
    if not first_piece.exists():
        raise RuntimeError(f"Expected first piece file was not written: {first_piece}")

    reader = vtk.vtkXMLImageDataReader()
    reader.SetFileName(str(first_piece))
    reader.Update()
    piece_data = reader.GetOutput()
    if piece_data is None:
        raise RuntimeError(f"Failed to read first piece for PVTI metadata: {first_piece}")

    return ImageGeometry(
        global_extent=source_geometry.global_extent,
        origin=source_geometry.origin,
        spacing=source_geometry.spacing,
        point_data=piece_data.GetPointData(),
        cell_data=piece_data.GetCellData(),
    )


def split_vti(input_file: str, output_pvti: str, options: SplitOptions) -> None:
    """Split a 3D image into a grid of sub-volumes and write a matching PVTI."""
    options.validate()

    source_data = _read_source_data(input_file)
    _normalize_array_names(source_data)
    _validate_source_data(source_data, input_file)

    geometry = _extract_geometry(source_data)
    piece_extents = _build_piece_extents(geometry, options)

    print(
        f"Splitting grid into {options.nx}x{options.ny}x{options.nz} "
        f"({options.nx * options.ny * options.nz} total pieces)..."
    )
    print(f"Source global extent: {geometry.global_extent}")

    output_path, base_name = _prepare_output(output_pvti)
    if options.jobs == 1:
        _write_piece_grid(source_data, output_path, base_name, piece_extents)
    else:
        print(
            "Writing pieces with "
            f"{min(options.jobs, len(piece_extents))} worker processes..."
        )
        try:
            _write_piece_grid_parallel(
                input_file,
                str(output_path),
                base_name,
                piece_extents,
                options.jobs,
            )
        except BrokenProcessPool as exc:
            print(
                "Warning: worker process terminated unexpectedly while writing "
                "pieces in parallel. Falling back to serial writing. "
                f"Original error: {exc}"
            )
            _write_piece_grid(source_data, output_path, base_name, piece_extents)

    header_geometry = _build_geometry_for_pvti_header(geometry, output_path, base_name)

    write_pvti_header(
        str(output_path),
        header_geometry,
        piece_extents,
        base_name,
    )
    print(f"Successfully generated master file: {output_path}")


def create_dummy_vti(filename: str) -> None:
    """Create a small sample 3D VTI file for testing."""
    img = vtk.vtkImageData()
    img.SetExtent(0, 30, 0, 30, 0, 30)
    img.SetOrigin(0, 0, 0)
    img.SetSpacing(1, 1, 1)

    elev = vtk.vtkElevationFilter()
    elev.SetInputData(img)
    elev.SetLowPoint(0, 0, 0)
    elev.SetHighPoint(30, 30, 30)
    elev.Update()

    writer = vtk.vtkXMLImageDataWriter()
    writer.SetFileName(filename)
    writer.SetInputConnection(elev.GetOutputPort())
    if writer.Write() != 1:
        raise RuntimeError(f"Failed to write dummy input file: {filename}")

    print(f"Created sample mock file: {filename}")


def main(argv=None) -> int:
    """Parse CLI arguments and split the requested 3D volume."""
    parser = argparse.ArgumentParser(
        prog="sitk-split-vtk-volume",
        description="Subdivide a 3D VTK-readable image into an arbitrary parallel block grid."
    )
    parser.add_argument(
        "-i",
        "--input",
        type=str,
        default="sample_input_3d.vti",
        help="Path to a 3-D image file, or to a directory containing a DICOM series.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=str,
        default="split_output.pvti",
        help="Path to the output master .pvti file.",
    )
    parser.add_argument(
        "-nx",
        type=int,
        default=2,
        help="Number of grid subdivisions along the X axis.",
    )
    parser.add_argument(
        "-ny",
        type=int,
        default=2,
        help="Number of grid subdivisions along the Y axis.",
    )
    parser.add_argument(
        "-nz",
        type=int,
        default=2,
        help="Number of grid subdivisions along the Z axis.",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=1,
        help="Number of worker processes used to write output pieces (default: 1).",
    )

    args = parser.parse_args(argv)

    if not os.path.exists(args.input):
        if args.input == "sample_input_3d.vti":
            create_dummy_vti(args.input)
        else:
            raise FileNotFoundError(f"Input file does not exist: {args.input}")

    split_options = SplitOptions(args.nx, args.ny, args.nz, args.jobs)
    split_vti(args.input, args.output, split_options)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
