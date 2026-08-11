"""Tests for split_vtk_volume.py reader routing and regression coverage."""
# pylint: disable=missing-function-docstring,missing-class-docstring,protected-access,wrong-import-position

from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
import SimpleITK as sitk

# split_vtk_volume depends on VTK at import time.
vtk = pytest.importorskip("vtk")

from sitk_tools import split_vtk_volume as svv


class TestReadRouting:
    def test_read_source_data_uses_sitk_for_non_vtk(self, monkeypatch):
        marker = object()

        monkeypatch.setattr(svv, "_is_vtk_native_input", lambda _: False)
        monkeypatch.setattr(svv, "_read_with_simpleitk", lambda _, extent=None: marker)

        def _fail_build_reader(_):
            raise AssertionError("_build_image_reader should not be used for non-VTK input")

        monkeypatch.setattr(svv, "_build_image_reader", _fail_build_reader)

        assert svv._read_source_data("input.mha") is marker

    def test_read_source_data_uses_vtk_reader_for_vtk_native(self, monkeypatch):
        marker = object()

        class DummyReader:
            def Update(self):
                return None

            def GetOutput(self):
                return marker

        monkeypatch.setattr(svv, "_is_vtk_native_input", lambda _: True)
        monkeypatch.setattr(svv, "_build_image_reader", lambda _: DummyReader())

        def _fail_read_with_sitk(_, extent=None):
            raise AssertionError("_read_with_simpleitk should not be used for VTK-native input")

        monkeypatch.setattr(svv, "_read_with_simpleitk", _fail_read_with_sitk)

        assert svv._read_source_data("piece.vti") is marker


class TestSplitRegression:
    def test_non_vtk_input_and_vti_resplit(self, tmp_path: Path):
        """Regression: ensure VTI outputs can be read back without bad allocation."""
        input_mha = tmp_path / "input.mha"
        first_pvti = tmp_path / "first_split.pvti"
        second_pvti = tmp_path / "second_split.pvti"

        img = sitk.GaussianSource(
            size=[20, 20, 20],
            mean=[10, 10, 10],
            sigma=[3, 3, 3],
            outputPixelType=sitk.sitkFloat32,
        )
        sitk.WriteImage(img, str(input_mha))

        svv.split_vti(str(input_mha), str(first_pvti), svv.SplitOptions(2, 2, 2, 1))
        assert first_pvti.exists()

        piece0 = tmp_path / "first_split_0.vti"
        assert piece0.exists()

        svv.split_vti(str(piece0), str(second_pvti), svv.SplitOptions(1, 1, 1, 1))
        assert second_pvti.exists()

    def test_pvti_point_arrays_match_piece_arrays(self, tmp_path: Path):
        """PVTI point-data descriptors must match piece array names for ParaView."""
        input_mha = tmp_path / "input.mha"
        output_pvti = tmp_path / "test.pvti"

        img = sitk.GaussianSource(
            size=[16, 16, 16],
            mean=[8, 8, 8],
            sigma=[2, 2, 2],
            outputPixelType=sitk.sitkFloat32,
        )
        sitk.WriteImage(img, str(input_mha))

        svv.split_vti(str(input_mha), str(output_pvti), svv.SplitOptions(2, 2, 2, 1))
        assert output_pvti.exists()

        root = ET.parse(output_pvti).getroot()
        p_image = root.find("PImageData")
        assert p_image is not None
        p_point_data = p_image.find("PPointData")
        assert p_point_data is not None
        expected_names = [
            arr.get("Name")
            for arr in p_point_data.findall("PDataArray")
            if arr.get("Name")
        ]
        assert expected_names
        assert "Array" not in expected_names

        piece0 = tmp_path / "test_0.vti"
        assert piece0.exists()

        reader = vtk.vtkXMLImageDataReader()
        reader.SetFileName(str(piece0))
        reader.Update()
        piece_data = reader.GetOutput().GetPointData()
        piece_names = {
            piece_data.GetArray(i).GetName()
            for i in range(piece_data.GetNumberOfArrays())
            if piece_data.GetArray(i) is not None and piece_data.GetArray(i).GetName()
        }

        assert set(expected_names).issubset(piece_names)
