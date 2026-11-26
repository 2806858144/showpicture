import numpy as np
import pytest

from editor.pipeline import EditSettings, output_size, render_composition, source_projection
from geometry.operations import Corrections


def project(matrix, points):
    coordinates = np.column_stack((points, np.ones(len(points)))) @ matrix.T
    return coordinates[:, :2] / coordinates[:, 2:]


def test_identity_projection_and_bounds():
    matrix, boundary = source_projection(11, 7, EditSettings(), preview=False)
    np.testing.assert_array_equal(matrix, np.eye(3))
    np.testing.assert_array_equal(boundary, [(-0.5, -0.5), (10.5, -0.5), (10.5, 6.5), (-0.5, 6.5)])


def test_quarter_turn_crop_and_mirror():
    settings = EditSettings(rotation=1, crop=(0.25, 0.25, 1, 1), geometry=Corrections(mirror_x=True))
    matrix, _ = source_projection(16, 12, settings, preview=False)
    pixels = np.array([[4, 0], [15, 8], [7, 3]])
    np.testing.assert_allclose(project(matrix, pixels), [(0, 0), (8, 11), (3, 3)], rtol=0, atol=1e-12)


@pytest.mark.parametrize("preview", [False, True])
@pytest.mark.parametrize("contain", [False, True])
def test_projected_pixels_match_rendered_image(preview, contain):
    width, height = 1520, 1280
    y, x = np.indices((height, width), dtype=np.float32)
    source = np.stack((255 * x / (width - 1), 255 * y / (height - 1), np.full_like(x, 122)), axis=2)
    source = np.rint(source).astype(np.uint8)
    settings = EditSettings(rotation=3, crop=(0.02, 0.06, 0.98, 0.92), rotation_angle=-16.5,
                            crop_rotation_corners=contain,
                            geometry=Corrections(angle=8, horizontal=22, vertical=-13, mirror_y=True))
    matrix, boundary = source_projection(width, height, settings, preview=preview)
    image = render_composition(source, settings, preview=preview)
    if not preview:
        assert image.shape[:2][::-1] == output_size(width, height, settings)
    assert boundary.shape == (4, 2)
    points = np.array([[740, 690], [710, 610], [800, 615], [880, 720]])
    mapped = project(matrix, points)
    np.testing.assert_allclose(project(np.linalg.inv(matrix), mapped), points, atol=1e-8)
    positions = np.rint(mapped).astype(int)
    observed = image[positions[:, 1], positions[:, 0]].astype(int)
    expected = source[points[:, 1], points[:, 0]].astype(int)
    np.testing.assert_allclose(observed, expected, atol=2, rtol=0)
