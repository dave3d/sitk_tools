#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "SimpleITK",
#   "numpy",
# ]
# ///

"""Scan a directory for DICOM series.

Can also convert all series to other formats with the '--convert' flag.

In conversion mode, the name of the output volume is derived from either the
series description (--name desc) or the series id (--name series).
Series description is the default.

The output volume type is specified with the suffix option. Default is '.nrrd'.
"""

import argparse
import logging
import os

import SimpleITK as sitk
import numpy as np

# Tags of interest to copy into output volumes
DICOM_TAGS = [
    "0008|0008",  # image type
    "0008|0020",  # acquisition date
    "0008|0030",  # study time
    "0008|103e",  # series description
    "0010|0010",  # patient name
    "0010|0020",  # patient ID
    "0020|000d",  # study instance UID
    "0020|000e",  # series instance UID
]


def get_meta(reader: sitk.ImageSeriesReader, key: str, default: str = "Unknown") -> str:
    """Safely retrieve a metadata value from a series reader."""
    try:
        return reader.GetMetaData(0, key)
    except RuntimeError:
        return default


def sanitize_name(name: str) -> str:
    """Replace spaces and slashes in a name to make it filesystem-safe."""
    name = name.rstrip()
    return name.translate(name.maketrans(" /", "_-", "*"))


def dump_metadata_from_reader(reader: sitk.ImageSeriesReader) -> None:
    """Dump the metadata dictionary from slice 0 of a loaded series reader."""
    logging.info("Dumping the meta data dictionary")
    for k in reader.GetMetaDataKeys(0):
        v = reader.GetMetaData(0, k)
        truncated = v[:99] + " ..." if len(v) > 255 else v
        print(f"  {k}: {truncated}")


def dump_metadata_from_file(fname: str) -> None:
    """Dump the metadata dictionary from a single DICOM file."""
    img = sitk.ReadImage(fname)
    print("Metadata Dictionary")
    for k in img.GetMetaDataKeys():
        v = img.GetMetaData(k)
        truncated = v[:99] + " ..." if len(v) > 255 else v
        print(f"  {k}: {truncated}")


def get_meta_from_file(fname: str, key: str, default: str = "Unknown") -> str:
    """Safely retrieve a DICOM metadata value from a single file."""
    reader = sitk.ImageFileReader()
    reader.SetFileName(fname)
    reader.ReadImageInformation()
    try:
        return reader.GetMetaData(key)
    except RuntimeError:
        return default


def build_output_name(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    series_id: str,
    dirname: str,
    suffix: str,
    name_src: int,
    series_description: str,
    ac_date: str,
    patient_name: str,
) -> str:
    """Derive the output filename from series metadata or series ID."""
    if series_description and name_src == 1:
        sd = sanitize_name(series_description)
        pn = sanitize_name(patient_name)
        name = f"{pn}-{ac_date}-{sd}"
    else:
        name = series_id

    return os.path.join(dirname, name + suffix)


def copy_dicom_tags_from_file(img: sitk.Image, fname: str) -> None:
    """Copy the DICOM tags of interest from a single source file."""
    reader = sitk.ImageFileReader()
    reader.SetFileName(fname)
    reader.ReadImageInformation()

    for k in DICOM_TAGS:
        try:
            v = reader.GetMetaData(k)
            if v:
                img.SetMetaData(k, v)
                logging.debug("  %s: %s", k, v)
        except RuntimeError:
            logging.debug("  %s: not found", k)


def parse_dicom_position(value: str) -> tuple[float, float, float] | None:
    """Parse a DICOM ImagePositionPatient value."""
    parts = value.split("\\")
    if len(parts) != 3:
        return None

    try:
        return (float(parts[0]), float(parts[1]), float(parts[2]))
    except ValueError:
        return None


def ensure_2d_slice(img: sitk.Image) -> sitk.Image:
    """Convert a 3D single-slice image to 2D for JoinSeries compatibility."""
    if img.GetDimension() == 3 and img.GetSize()[2] == 1:
        size = [img.GetSize()[0], img.GetSize()[1], 0]
        index = [0, 0, 0]
        return sitk.Extract(img, size, index)
    return img


def read_series_by_joining_slices(  # pylint: disable=too-many-locals
    fnames: tuple[str, ...],
) -> tuple[sitk.Image, str]:
    """Read a series by loading each file individually and stacking slices.

    If the input files do not all share the same slice geometry, the largest
    homogeneous group is selected and converted.
    """
    if not fnames:
        raise RuntimeError("No filenames provided for fallback series reading.")

    groups: dict[tuple[int, ...], list[tuple[str, sitk.Image]]] = {}

    for fname in fnames:
        try:
            img = sitk.ReadImage(fname)
        except RuntimeError as exc:
            raise RuntimeError(f"Failed to read DICOM slice: {fname}") from exc

        img = ensure_2d_slice(img)
        shape = tuple(sitk.GetArrayFromImage(img).shape)
        groups.setdefault(shape, []).append((fname, img))

    selected_shape, selected_entries = max(groups.items(), key=lambda item: len(item[1]))
    if len(groups) > 1:
        logging.warning(
            "Fallback series conversion saw %d slice shapes; using the largest "
            "group %s with %d files.",
            len(groups),
            selected_shape,
            len(selected_entries),
        )

    selected_fnames = [fname for fname, _ in selected_entries]
    slices = [img for _, img in selected_entries]

    positions: list[tuple[float, float, float]] = []
    for fname in selected_fnames:
        reader = sitk.ImageFileReader()
        reader.SetFileName(fname)
        reader.ReadImageInformation()
        try:
            pos = parse_dicom_position(reader.GetMetaData("0020|0032"))
        except RuntimeError:
            pos = None
        if pos is not None:
            positions.append(pos)

    first = slices[0]
    stacked = np.stack([sitk.GetArrayFromImage(img) for img in slices], axis=0)
    volume = sitk.GetImageFromArray(stacked)

    spacing = list(first.GetSpacing())
    spacing.append(1.0)
    if len(positions) >= 2:
        z_diffs = [abs(positions[i + 1][2] - positions[i][2]) for i in range(len(positions) - 1)]
        z_diffs = [diff for diff in z_diffs if diff > 0]
        if z_diffs:
            spacing[2] = sorted(z_diffs)[len(z_diffs) // 2]
    volume.SetSpacing(tuple(spacing))

    origin = list(first.GetOrigin())
    if len(origin) == 2:
        origin.append(positions[0][2] if positions else 0.0)
    volume.SetOrigin(tuple(origin))

    direction = first.GetDirection()
    if len(direction) == 4:
        volume.SetDirection(
            (direction[0], direction[1], 0.0, direction[2], direction[3], 0.0, 0.0, 0.0, 1.0)
        )

    return volume, selected_fnames[0]


def process_series(
    isr: sitk.ImageSeriesReader,
    series_id: str,
    fnames: tuple,
    dirname: str,
    args: argparse.Namespace,
) -> None:
    """Convert a single DICOM series to a volume file."""
    logging.info("Converting series %s (%d files)", series_id, len(fnames))

    metadata_fname = fnames[0]
    isr.SetFileNames(fnames)
    try:
        isr.MetaDataDictionaryArrayUpdateOn()
        isr.LoadPrivateTagsOn()
        img = isr.Execute()
    except RuntimeError as exc:
        logging.warning(
            "Series reader failed for %s with metadata streaming enabled; retrying "+
            "without metadata/private-tag streaming. Error: %s",
            series_id,
            exc,
        )
        isr = sitk.ImageSeriesReader()
        isr.SetFileNames(fnames)
        try:
            img = isr.Execute()
        except RuntimeError as retry_exc:
            logging.warning(
                "Series reader still failed for %s; falling back to per-slice stacking. Error: %s",
                series_id,
                retry_exc,
            )
            img, metadata_fname = read_series_by_joining_slices(fnames)
    logging.debug("%s", img)

    if args.verbose > 1 or args.dict:
        dump_metadata_from_file(metadata_fname)

    series_description = get_meta_from_file(metadata_fname, "0008|103e", "UnknownSeries")
    ac_date = get_meta_from_file(metadata_fname, "0008|0020", "UnknownDate")
    patient_name = get_meta_from_file(metadata_fname, "0010|0010", "UnknownName")

    outname = build_output_name(
        series_id,
        dirname,
        args.suffix,
        args.name_src,
        series_description,
        ac_date,
        patient_name,
    )

    copy_dicom_tags_from_file(img, metadata_fname)

    if os.path.exists(outname):
        logging.warning("%s already exists. Overwriting.", outname)

    print(f"Writing {outname}")
    sitk.WriteImage(img, outname, useCompression=True)


def series_matches_filter(
    metadata_fname: str,
    match_tag: tuple[str, str] | None,
) -> bool:
    """Return True when the series metadata satisfies the requested tag filter."""
    if match_tag is None:
        return True

    tag_key, expected_value = match_tag
    actual_value = get_meta_from_file(metadata_fname, tag_key, "")
    return expected_value in actual_value


def get_series_filter_status(
    metadata_fname: str,
    match_tag: tuple[str, str] | None,
) -> tuple[bool, str | None, str | None]:
    """Return match status and compared values for a series metadata filter."""
    if match_tag is None:
        return True, None, None

    tag_key, expected_value = match_tag
    actual_value = get_meta_from_file(metadata_fname, tag_key, "")
    return expected_value in actual_value, actual_value, expected_value


def get_series_ids(
    isr: sitk.ImageSeriesReader,
    dirname: str,
    recursive: bool,
) -> tuple[str, ...]:
    """Return series IDs for a directory, honoring recursive mode when supported."""
    try:
        if recursive:
            # Newer SimpleITK builds expose recursive scanning on series ID lookup.
            try:
                return tuple(isr.GetGDCMSeriesIDs(dirname, False, True, False))
            except TypeError:
                pass

        return tuple(isr.GetGDCMSeriesIDs(dirname))
    except RuntimeError as exc:
        # GDCM can throw on malformed/unsupported DICOM data; skip this directory.
        logging.warning("Skipping %s: %s", dirname, exc)
        return ()


def discover_series(
    isr: sitk.ImageSeriesReader,
    dirname: str,
    recursive: bool,
) -> list[tuple[str, str]]:
    """Discover (series_id, directory) pairs to process."""
    search_dirs = [dirname]
    if recursive:
        search_dirs = [root for root, _, _ in os.walk(dirname)]

    discovered: list[tuple[str, str]] = []
    for search_dir in search_dirs:
        series_ids = get_series_ids(isr, search_dir, False)
        for series_id in series_ids:
            discovered.append((series_id, search_dir))

    return discovered


def scan_directory(dirname: str, args: argparse.Namespace) -> None:
    """Scan a single directory for DICOM series and optionally convert them."""
    print(f"\nDirectory: {dirname}")
    isr = sitk.ImageSeriesReader()
    series_entries = discover_series(isr, dirname, args.recursive)

    print(f"\nSeries IDs ({len(series_entries)} found)")
    for series_id, series_dir in series_entries:
        print(f"  {series_id}  @ {series_dir}")
    print()

    for series_id, series_dir in series_entries:
        fnames = isr.GetGDCMSeriesFileNames(series_dir, series_id, False, False, False)
        print(f"\nSeries: {series_id}  ({len(fnames)} files)  from {series_dir}")
        logging.debug("  Files: %s", fnames)

        match_ok, actual_value, expected_value = get_series_filter_status(
            fnames[0], args.match_tag
        )
        if args.match_tag:
            tag_key = args.match_tag[0]
            status = "MATCH" if match_ok else "NO MATCH"
            print(
                f"  Filter {status}: {tag_key} actual='{actual_value}' "
                f"expected contains '{expected_value}'"
            )

        if args.convert and len(fnames) >= args.thickness:
            if not match_ok:
                tag_key = args.match_tag[0]
                logging.info(
                    "Skipping series %s due to tag mismatch: %s='%s' (expected '%s')",
                    series_id,
                    tag_key,
                    actual_value,
                    expected_value,
                )
                continue
            process_series(isr, series_id, fnames, dirname, args)
        elif args.dict and len(fnames) >= args.thickness:
            dump_metadata_from_file(fnames[0])


def parse_args(argv=None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        prog="sitk-dicomseries",
        description="Scan directory trees for DICOM series and optionally convert them."
    )
    parser.add_argument("directories", nargs="+", metavar="dicom_directory",
                        help="One or more directories to scan for DICOM series.")
    parser.add_argument("-v", "--verbose", action="count", default=0,
                        help="Increase verbosity level (use -vv for debug output).")
    parser.add_argument("-r", "--recursive", action="store_true",
                        help="Search directories recursively.")
    parser.add_argument("-c", "--convert", action="store_true",
                        help="Convert each series to a volume.")
    parser.add_argument("-d", "--dict", action="store_true",
                        help="Print the metadata dictionary.")
    parser.add_argument("-s", "--suffix", default=".nrrd", metavar="string",
                        help="Output volume file suffix (default: .nrrd).")
    parser.add_argument("-t", "--thickness", type=int, default=20, metavar="int",
                        help="Minimum Z thickness in slices for conversion (default: 20).")
    parser.add_argument(
        "-n", "--name", dest="name_src", default="desc",
        choices=["desc", "series"],
        help="Output naming source: 'desc' (series description) or 'series' (series ID).",
    )
    parser.add_argument(
        "--match-tag",
        nargs=2,
        metavar=("KEY", "VALUE"),
        default=None,
        help=(
            "Only convert series when DICOM tag KEY equals VALUE "
            "(for example: --match-tag 0008|0008 ORIGINAL\\PRIMARY)."
        ),
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    """Entry point: parse arguments and scan/convert DICOM series."""
    args = parse_args(argv)

    log_level = logging.WARNING
    if args.verbose == 1:
        log_level = logging.INFO
    elif args.verbose >= 2:
        log_level = logging.DEBUG
    logging.basicConfig(level=log_level, format="%(levelname)s: %(message)s")

    # Map name choice to an integer for internal use
    args.name_src = 1 if args.name_src == "desc" else 2

    print("\ndicomseries.py\n")
    logging.info("recursive:  %s", args.recursive)
    logging.info("convert:    %s", args.convert)
    logging.info("suffix:     %s", args.suffix)
    logging.info("min thickness: %d", args.thickness)
    if args.match_tag:
        logging.info("match tag:  %s == %s", args.match_tag[0], args.match_tag[1])

    for dirname in args.directories:
        scan_directory(dirname, args)

    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
