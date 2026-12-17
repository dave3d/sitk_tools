#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "SimpleITK",
# ]
# ///


"""  A test script that I wrote to exercise SimpleITK a bit """

import platform
import SimpleITK as sitk


def draw_text(img, text="Dave was here", position=(2, 2)):
    """Draw text on a SimpleITK image.

    Args:
        img (SimpleITK.Image): The input image.
        text (str): The text to draw.
        position (tuple): The (x, y) position to draw the text.

    Returns:
        SimpleITK.Image: The annotated image.
    """
    # Keep optional annotation dependencies lazy so the viewer works without them.
    try:
        import numpy as np  # pylint: disable=import-outside-toplevel
        from PIL import Image, ImageDraw, ImageFont  # pylint: disable=import-outside-toplevel
    except ImportError as e:
        raise ImportError("Required libraries not found: numpy and PIL") from e

    # img is your 2D SimpleITK image.
    # Convert to 8-bit for display; this changes the intensity scale.
    display = sitk.Cast(sitk.RescaleIntensity(img, 0, 225), sitk.sitkUInt8)

    pil_img = Image.fromarray(sitk.GetArrayFromImage(display))
    draw = ImageDraw.Draw(pil_img)
    font = ImageFont.load_default()

    draw.text(position, text, fill=255, font=font)  # (x, y) in pixels

    annotated = sitk.GetImageFromArray(np.array(pil_img))
    annotated.CopyInformation(img)
    return annotated

def main(argv=None):
    """CLI entry point."""
    _ = argv
    print(platform.python_version())
    print(platform.platform())
    print(sitk)
    print(sitk.Version())

    gauss = sitk.GaussianSource(
        sitk.sitkFloat32, [128, 128, 128], [32.0, 32.0, 32.0], [64.0, 64.0, 64.0]
    )

    deriv = sitk.Derivative(gauss)

    result = sitk.RescaleIntensity(deriv, 0.0, 255.0)

    result = sitk.Cast(result, sitk.sitkUInt8)

    cut_slice = result[:, :, 64]

    try:
        mytext = sitk.Version().ExtendedVersionString()
        mytext = mytext.replace(": ", ":\n    ")
        annotate_slice = draw_text(cut_slice, mytext)
    except ImportError as e:
        print("Failed to annotate slice:", e)
        annotate_slice = cut_slice

    sitk.Show(
        annotate_slice,
        "python "
        + platform.python_version()
        + "; SimpleITK "
        + sitk.Version_VersionString(),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
