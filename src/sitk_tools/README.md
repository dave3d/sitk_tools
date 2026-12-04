# sitk_tools package

This folder contains the Python modules for the SimpleITK image-processing
utilities. See the [project README](../../README.md) for installation,
requirements, and descriptions of the available tools.

After installing the project from the repository root, run a module with:

```bash
python -m sitk_tools.resample_to_volume --help
python -m sitk_tools.registration_test
```

`python -m sitk_tools --list` lists the package's existing command-line modules.
Some modules also have installed console commands; see the project README for
examples.

## Registration smoke test

`registration_test.py` registers two synthetic 2D Gaussian images using a
translation transform, a mean-squares metric, and regular-step gradient descent.
It prints the expected and estimated fixed-to-moving translations, the error,
the final metric, and the optimizer's stop condition.

The known translation is `(5, -3)` pixels. The script exits with a nonzero
status if the translation error is non-finite or greater than 0.5 pixels.
No input images or image viewer are required.
