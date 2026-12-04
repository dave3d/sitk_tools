#!/usr/bin/env python3
"""A reproducible SimpleITK translation-registration smoke test."""

import math

import SimpleITK as sitk


def main():
    """Register two synthetic images with a known displacement."""
    expected_translation = (5.0, -3.0)
    fixed_center = (60.0, 64.0)
    moving_center = tuple(
        center + offset for center, offset in zip(fixed_center, expected_translation)
    )
    fixed = sitk.GaussianSource(
        sitk.sitkFloat32, [128, 128], [12.0, 18.0], fixed_center
    )
    moving = sitk.GaussianSource(
        sitk.sitkFloat32, [128, 128], [12.0, 18.0], moving_center
    )

    registration = sitk.ImageRegistrationMethod()
    registration.SetMetricAsMeanSquares()
    registration.SetInterpolator(sitk.sitkLinear)
    registration.SetOptimizerAsRegularStepGradientDescent(
        learningRate=2.0,
        minStep=0.001,
        numberOfIterations=200,
        gradientMagnitudeTolerance=1e-8,
    )
    registration.SetInitialTransform(sitk.TranslationTransform(2))
    transform = registration.Execute(fixed, moving)

    translation = transform.GetParameters()
    error = math.dist(translation, expected_translation)
    print(f"Expected fixed-to-moving translation: {expected_translation}")
    print(f"Estimated fixed-to-moving translation: {translation}")
    print(f"Translation error: {error:.6f}")
    print(f"Final mean-squares metric: {registration.GetMetricValue():.6f}")
    print(f"Optimizer stop condition: {registration.GetOptimizerStopConditionDescription()}")
    if error > 0.5 or not math.isfinite(error):
        print("Registration failed: translation error exceeds tolerance.")
        return 1
    print("Registration passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
