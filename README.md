# sitk_tools

A collection of Python utility scripts for medical image processing built on [SimpleITK](https://simpleitk.org/).

## Package Layout

This repository now uses a standard `src` layout for packaging:

```
src/
    sitk_tools/
        ...modules...
tests/
pyproject.toml
```

The original top-level scripts are still present for compatibility, while the installable package lives under `src/sitk_tools`.

## Requirements

- Python 3.10+
- [SimpleITK](https://simpleitk.readthedocs.io/en/master/gettingStarted.html) (`pip install SimpleITK`)
- NumPy (`pip install numpy`) — required by `histo.py` and `resample_to_volume.py`
- VTK (`pip install vtk`) — optional extra (install via `pip install ".[vtk]"`)

## Installation

A `pyproject.toml` is provided. Install all core dependencies with:

```bash
pip install .
```

For editable development installs:

```bash
pip install -e ".[dev]"
```

Or using [uv](https://docs.astral.sh/uv/):

```bash
uv sync
```

To include the optional VTK dependency:

```bash
pip install ".[vtk]"
```

To include development tools (pytest):

```bash
pip install ".[dev]"
```

## Scripts

After installation, you can run tools as Python modules, for example:

```bash
python -m sitk_tools.resample_to_volume --help
python -m sitk_tools.split_vtk_volume --help
```

Several console scripts are also installed:

```bash
sitk-resample-to-volume --help
sitk-split-vtk-volume --help
sitk-dicomseries --help
```

### `bound_obj.py`
Find the bounding box of an object in a binary image.
```
python bound_obj.py <image> [threshold]
```

### `compareimages.py`
Compare two or more images by computing difference images and printing statistics (mean, min, max, sigma, sum).
```
python compareimages.py <image1> <image2> [image3 ...]
```

### `dicomseries.py`
Scan a directory for DICOM series and optionally convert them to other formats (default: `.nrrd`).
```
python dicomseries.py <directory>
python dicomseries.py --convert --suffix .nrrd --name desc <directory>
```

### `dictdump.py`
Dump the metadata dictionary of one or more image files.
```
python dictdump.py <image> [image2 ...]
```

### `extract_objects.py`
Extract the N largest connected objects from a binary mask image, with optional morphological cleanup.
```
python extract_objects.py <mask_image> [options]
```

### `extract_subimages.py`
Extract separate sub-images from a composite color image, assuming a black background.
```
python extract_subimages.py <image> [image2 ...]
```

### `hdr2mhd.py`
Convert a mouse scan header file (`.hdr` / `.img`) to MetaIO format (`.mhd`).
```
python hdr2mhd.py <header_file.hdr>
```

### `histo.py`
Compute and print the histogram of an image. Defaults to the Hounsfield unit range `[-1000, 2000]` for CT data.
```
python histo.py <image>
```

### `lmreg.py`
Perform landmark-based registration between a fixed and moving image using SimpleITK.
```
python lmreg.py --fixed <fixed_image> --moving <moving_image> \
                <fixed_points> <moving_points> [output_transform.tfm]
```
Point files should be in Elastix format (6-line files with 4 coordinate lines).

### `mkdicom.py`
Convert a 3D image to a DICOM slice series. Each Z slice is written as an individual `.dcm` file sharing a common Series Instance UID so viewers recognise them as one series. Sets standard DICOM tags including Image Position Patient, Image Orientation Patient, Slice Thickness, Window Center/Width, and Study/Series UIDs.
```
python mkdicom.py [input_image]
```
Defaults to `teapot.nrrd` when no argument is given. Accepts any format SimpleITK supports.

### `merge_slices.py`
Merge a directory of 2D slice images (e.g., nnUNet output) into a single 3D volume. Supports an optional pickle metadata file to restore original volume geometry.
```
python merge_slices.py <slice_dir> [metadata.pkl] [output.nii.gz]
```

### `paint_points.py`
Paint a list of 2D points (as filled squares) into a specified color channel of an image. Intended as a utility module imported by other scripts.

### `query_vol.py`
Print detailed information about a volume: size, spacing, origin, direction, physical bounds, and histogram.
```
python query_vol.py <image>
```

### `removemetadata.py`
Strip all metadata from an image and write the clean result to a new file.
```
python removemetadata.py [--verbose] <input_file> <output_file>
```

### `resample_to_volume.py`
Resample an arbitrary set of images into a single uniform 3D volume.  Each input is resampled
into a common reference grid defined by the bounding box of all inputs, so images with
different sizes, spacings, origins, and orientations are handled correctly.

For DICOM series with irregular slice spacing or gaps, use `-D` instead of passing files
directly — it reads every `.dcm` file individually and places each slice at its true
Image Position Patient coordinate, filling gaps by linear interpolation.

```
python resample_to_volume.py [options] image1 image2 ... output_volume
python resample_to_volume.py [options] -D dicom_dir output_volume
```

| Option | Description |
|--------|-------------|
| `-s`, `--spacing MM` | Isotropic output voxel spacing in mm (default: finest input spacing) |
| `-x`/`-y`/`-z MM` | Per-axis output spacing |
| `-t`, `--thickness MM` | Slice thickness for promoted 2-D inputs; defaults to the DICOM `SliceThickness` tag when using `-D` |
| `-D`, `--dicom-dir DIR` | Directory of DICOM slices to load individually (repeatable) |
| `-i`, `--interp STR` | Interpolator: `linear` (default), `nearest`, `bspline`, `gaussian` |
| `-p`, `--pad VALUE` | Fill value for voxels outside every input image (default: `0`) |
| `-v`, `--verbose` | Print progress information |

### `resizeVol.py`
Linearly resample a volume to a new voxel size. Unspecified dimensions are left unchanged.
```
python resizeVol.py <input> <output> <x> <y> <z>
```

### `show.py`
Display one or more images in Fiji/ImageJ via SimpleITK's `Show` function. Supports intensity scaling.
```
python show.py [--scale <factor>] <image> [image2 ...]
```

### `split_vtk_volume.py`
Split a 3D VTK image volume into an `nx x ny x nz` grid of `.vti` pieces and write a matching `.pvti` master file.
Input can be either a single 3D image file (for example: `.vti`, `.mhd/.mha`, `.nii/.nii.gz`, `.nrrd`, `.vtk`) or a directory containing a DICOM series.
```
python split_vtk_volume.py -i <input_image_or_dicom_dir> -o <output.pvti> -nx 2 -ny 2 -nz 2
```

### `sitk_test.py`
A smoke-test script that prints Python and SimpleITK version information and exercises a few basic filters (Gaussian source, derivative, intensity rescale).

### `registration_test.py`
Register two synthetic 2D images with a known translation. Prints the estimated
fixed-to-moving translation and optimizer result, and exits nonzero if the
translation error exceeds 0.5 pixels. No input files or viewer are needed.
```
python registration_test.py
python -m sitk_tools.registration_test
```

### `vector.py`
Utility library providing basic 3D vector math: `add`, `subtract`, `dot`, `scale`, `normalize`, `cross`, `length`.

## License

See [LICENSE](LICENSE).
