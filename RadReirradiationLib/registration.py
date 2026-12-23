"""CT to CT registration engine of RadReirradiation (rigid, affine and deformable).

It only needs SimpleITK and NumPy (both included in 3D Slicer), so it can be tested without Slicer.

Conventions: images are SimpleITK images in LPS, distances are in mm and CT values in HU.
Every transform maps points of the fixed CT to the moving CT, as needed to resample the moving images.
"""
import time

import numpy as np
import SimpleITK as sitk

AIR = -1000.0

# spacing: working voxel size (mm) of the whole-body stages and of the deformable registration
# roi_spacing: working voxel size (mm) of the rigid refinement inside the region of interest
# The result depends only on the profile and not on the computer, so that a laptop and a clinical
# workstation give equivalent registrations.
QUALITY_PROFILES = {
    "fast": {"spacing": 4.0, "roi_spacing": 3.0, "iterations": (60, 40, 15)},
    "standard": {"spacing": 3.0, "roi_spacing": 2.0, "iterations": (80, 50, 20)},
    "high": {"spacing": 2.0, "roi_spacing": 1.5, "iterations": (100, 80, 40)},
}

SEARCH_SPACING = 8.0  # mm, only for the initial position
MIN_ROI_SIZE = 40.0  # mm
FIELD_STIFFNESS = 7.5  # mm, Gaussian smoothing of the displacement field


class RegistrationCancelled(Exception):
    """The user cancelled the registration."""


class RegistrationResult:
    """linear: 4x4 matrix (LPS, fixed to moving). field: displacement field applied before it, or None."""

    def __init__(self, linear, field, stats):
        self.linear = linear
        self.field = field
        self.stats = stats

    def transform(self):
        linear = _affineFromMatrix(self.linear)
        if self.field is None:
            return linear
        composite = sitk.CompositeTransform(3)
        composite.AddTransform(linear)
        composite.AddTransform(sitk.DisplacementFieldTransform(sitk.Image(self.field)))  # applied first
        return composite


# ------------------------------------------------------------------------------------------------
# Images
# ------------------------------------------------------------------------------------------------
def _bounds(image):
    """Limits (LPS) of the voxel centers, for any orientation of the image."""
    size = image.GetSize()
    corners = np.array([image.TransformIndexToPhysicalPoint([i, j, k]) for i in (0, size[0] - 1)
                        for j in (0, size[1] - 1) for k in (0, size[2] - 1)])
    return corners.min(axis=0), corners.max(axis=0)


def _workingImage(image, spacing, bounds=None):
    """CT on an isotropic grid aligned with the patient axes, optionally cropped to bounds."""
    image = sitk.Clamp(image, sitk.sitkFloat32, AIR, 1500.0)
    factors = [max(1, min(size, int(round(spacing / s)))) for s, size in zip(image.GetSpacing(), image.GetSize())]
    image = sitk.BinShrink(image, factors)  # averages the voxels, so there is no aliasing and less noise
    low, high = _bounds(image)
    if bounds is not None:
        low, high = np.maximum(low, bounds[0]), np.minimum(high, bounds[1])
    if np.any(high - low < 4 * spacing):
        raise ValueError("The registration region does not contain enough of the CT.")
    size = (np.floor((high - low) / spacing) + 1).astype(int).tolist()
    return sitk.Resample(image, size, sitk.Transform(), sitk.sitkLinear, low.tolist(), [float(spacing)] * 3,
                         (1, 0, 0, 0, 1, 0, 0, 0, 1), AIR)


def _bodyMask(image):
    """Patient without couch or immobilization devices; lungs and other air cavities are included."""
    radius = max(1, int(round(6.0 / image.GetSpacing()[0])))
    opened = sitk.BinaryMorphologicalOpening(image > -300, [radius] * 3)
    components = sitk.RelabelComponent(sitk.ConnectedComponent(opened))
    body = sitk.GetArrayFromImage(components == 1)
    if not body.any():
        raise ValueError("No patient was found in the CT. Check the CTs selected in Panel 1.")
    for k in range(body.shape[0]):
        body[k] = sitk.GetArrayFromImage(sitk.BinaryFillhole(sitk.GetImageFromArray(body[k])))
    mask = sitk.GetImageFromArray(body)
    mask.CopyInformation(image)
    # Recovers the skin removed by the opening and adds some air, so that the skin line guides the registration
    return sitk.BinaryDilate(mask, [max(1, radius // 2)] * 3)


def defaultRoi(image):
    """Box (low, high) in LPS around the center of the patient, as starting point for the user."""
    image = _workingImage(image, SEARCH_SPACING)
    filled = np.nonzero(sitk.GetArrayFromImage(_bodyMask(image)))[::-1]  # x, y, z
    origin = np.array(image.GetOrigin())
    low = origin + np.array([axis.min() for axis in filled]) * SEARCH_SPACING
    high = origin + np.array([axis.max() for axis in filled]) * SEARCH_SPACING
    center, half = (low + high) / 2.0, (high - low) / 2.0 * np.array([0.6, 1.0, 0.6])
    half = np.maximum(half, MIN_ROI_SIZE)
    return center - half, center + half


def _patientOnly(image):
    mask = _bodyMask(image)
    return sitk.Mask(image, mask, AIR), mask


# ------------------------------------------------------------------------------------------------
# Linear transforms
# ------------------------------------------------------------------------------------------------
def _affineFromMatrix(matrix):
    transform = sitk.AffineTransform(3)
    transform.SetMatrix(np.asarray(matrix)[:3, :3].ravel().tolist())
    transform.SetTranslation(np.asarray(matrix)[:3, 3].tolist())
    return transform


def _matrixFromTransform(transform):
    origin = np.array(transform.TransformPoint((0.0, 0.0, 0.0)))
    matrix = np.eye(4)
    for axis in range(3):
        point = [0.0, 0.0, 0.0]
        point[axis] = 1.0
        matrix[:3, axis] = np.array(transform.TransformPoint(point)) - origin
    matrix[:3, 3] = origin
    return matrix


def _centeredRigid(matrix, center):
    """Euler transform equal to the matrix, rotating around the center of the registered region."""
    matrix = np.asarray(matrix, dtype=float)
    center = np.asarray(center, dtype=float)
    transform = sitk.Euler3DTransform()
    transform.SetCenter(center.tolist())
    # Orthonormal matrix: ITK rejects rotations with rounding errors
    u, _, vt = np.linalg.svd(matrix[:3, :3])
    transform.SetMatrix((u @ vt).ravel().tolist())
    transform.SetTranslation((matrix[:3, :3] @ center + matrix[:3, 3] - center).tolist())
    return transform


def _initialSearch(fixed, moving):
    """Best translation over ALL the possible ones: normalized cross-correlation computed with FFT.

    It does not depend on the starting point, so it works when the CTs have different lengths and their
    centers are different anatomical levels."""
    f = np.clip(sitk.GetArrayFromImage(fixed), AIR, 600) - AIR
    m = np.clip(sitk.GetArrayFromImage(moving), AIR, 600) - AIR
    shape = [a + b - 1 for a, b in zip(f.shape, m.shape)]

    def spectrum(array):
        return np.fft.rfftn(array, shape)

    def correlate(a, b):
        return np.fft.irfftn(np.conj(a) * b, shape)

    f1, m1 = spectrum(np.ones_like(f)), spectrum(np.ones_like(m))
    fs, ms = spectrum(f), spectrum(m)
    overlap = np.maximum(correlate(f1, m1), 1e-3)
    sum_f, sum_m = correlate(fs, m1), correlate(f1, ms)
    covariance = correlate(fs, ms) - sum_f * sum_m / overlap
    variance_f = np.maximum(correlate(spectrum(f * f), m1) - sum_f ** 2 / overlap, 0)
    variance_m = np.maximum(correlate(f1, spectrum(m * m)) - sum_m ** 2 / overlap, 0)
    norm = np.sqrt(variance_f * variance_m)
    # At least half of the shortest CT must overlap, so that thin overlaps with a casual match are ignored
    valid = (overlap >= 0.5 * min(f.size, m.size)) & (norm > 1e-3 * norm.max())
    score = np.where(valid, covariance / np.maximum(norm, 1e-6), -1.0)
    peak = np.unravel_index(np.argmax(score), score.shape)
    lag = np.array([p if p < n else p - s for p, n, s in zip(peak, m.shape, shape)])
    matrix = np.eye(4)
    matrix[:3, 3] = lag[::-1] * np.array(fixed.GetSpacing()) + np.array(moving.GetOrigin()) - np.array(
        fixed.GetOrigin())
    return matrix


def _optimizeLinear(fixed, mask, moving, transform, shrink_factors, sampling, tick):
    """Multi-resolution registration with Mattes mutual information. Returns (transform, metric)."""
    method = sitk.ImageRegistrationMethod()
    method.SetMetricAsMattesMutualInformation(40)
    method.SetMetricFixedMask(mask)
    method.SetMetricSamplingStrategy(method.REGULAR)  # not random: the same input gives the same result
    method.SetMetricSamplingPercentagePerLevel(list(sampling))
    method.SetInterpolator(sitk.sitkLinear)
    method.SetOptimizerAsRegularStepGradientDescent(learningRate=2.0, minStep=0.01, numberOfIterations=100,
                                                    relaxationFactor=0.6, gradientMagnitudeTolerance=1e-8)
    method.SetOptimizerScalesFromPhysicalShift()
    method.SetShrinkFactorsPerLevel(list(shrink_factors))
    method.SetSmoothingSigmasPerLevel([f / 2.0 if f > 1 else 0.0 for f in shrink_factors])
    method.SmoothingSigmasAreSpecifiedInPhysicalUnitsOff()
    method.SetInitialTransform(transform, inPlace=False)
    method.AddCommand(sitk.sitkIterationEvent, tick)
    result = method.Execute(fixed, moving)
    tick(raise_cancel=True)
    return result, method.GetMetricValue()


# ------------------------------------------------------------------------------------------------
# Deformable
# ------------------------------------------------------------------------------------------------
def _optimizeField(fixed, moving, iterations, tick):
    """Multi-resolution symmetric demons. Both images must already be on the same grid."""
    field = None
    for level, (factor, number) in enumerate(zip((4, 2, 1), iterations)):
        if min(fixed.GetSize()) // factor < 8:
            continue
        f = sitk.BinShrink(fixed, [factor] * 3) if factor > 1 else fixed
        m = sitk.BinShrink(moving, [factor] * 3) if factor > 1 else moving
        demons = sitk.FastSymmetricForcesDemonsRegistrationFilter()
        demons.SetNumberOfIterations(number)
        demons.SetSmoothDisplacementField(True)
        demons.SetStandardDeviations(max(2.5, FIELD_STIFFNESS / f.GetSpacing()[0]))  # voxels
        demons.SetMaximumUpdateStepLength(2.0)
        demons.SetIntensityDifferenceThreshold(1.0)
        demons.AddCommand(sitk.sitkIterationEvent, lambda d=demons: tick(process=d))
        if field is None:
            field = demons.Execute(f, m)
        else:
            field = demons.Execute(f, m, _resampleField(field, f))
        tick(raise_cancel=True)
    return _resampleField(field, fixed)


def _resampleField(field, reference):
    """Resamples the field, repeating the values of the border outside of it."""
    resampler = sitk.ResampleImageFilter()
    resampler.SetReferenceImage(reference)
    resampler.SetOutputPixelType(sitk.sitkVectorFloat64)
    resampler.SetInterpolator(sitk.sitkLinear)
    resampler.SetUseNearestNeighborExtrapolator(True)
    return resampler.Execute(field)


def _fadeOut(field):
    """Extends the field so that it decreases smoothly to zero outside of the registered region."""
    spacing = field.GetSpacing()[0]
    array = sitk.GetArrayFromImage(field)
    border = max(np.linalg.norm(np.take(array, i, axis=a), axis=-1).max() for a in range(3) for i in (0, -1))
    width = max(20.0, 4.0 * border)  # wide enough to avoid folding
    pad = int(np.ceil(width / spacing))
    array = np.pad(array, [(pad, pad)] * 3 + [(0, 0)], mode="edge")
    distance_sq = 0.0
    for axis in range(3):
        n = array.shape[axis]
        index = np.arange(n)
        outside = np.maximum(np.maximum(pad - index, index - (n - 1 - pad)), 0) * spacing
        distance_sq = distance_sq + (outside ** 2).reshape([-1 if a == axis else 1 for a in range(3)])
    weight = 0.5 * (1 + np.cos(np.pi * np.clip(np.sqrt(distance_sq) / (pad * spacing), 0, 1)))
    output = sitk.GetImageFromArray(array * weight[..., None], isVector=True)
    output.SetSpacing(field.GetSpacing())
    output.SetOrigin((np.array(field.GetOrigin()) - pad * spacing).tolist())
    return output


def _jacobian(field):
    return sitk.GetArrayFromImage(sitk.DisplacementFieldJacobianDeterminant(field))


def _withoutFolding(field):
    """Smooths the field until no tissue is folded (Jacobian > 0 everywhere)."""
    for _ in range(10):
        output = _fadeOut(field)
        jacobian = _jacobian(output)
        if jacobian.min() > 0.05:
            return output, jacobian
        field = sitk.SmoothingRecursiveGaussian(field, [FIELD_STIFFNESS] * 3)
    raise ValueError("The deformable registration is not anatomically plausible (tissue folding).\n"
                     "Use the rigid registration, or improve the alignment or the region of interest.")


# ------------------------------------------------------------------------------------------------
# Quality
# ------------------------------------------------------------------------------------------------
def _similarity(fixed, mask, moving, transform):
    """Correlation (0 to 1) of the two CTs in the registered region, where both have data."""
    warped = sitk.GetArrayFromImage(sitk.Resample(moving, fixed, transform, sitk.sitkLinear, -5000.0))
    inside = (sitk.GetArrayViewFromImage(mask) > 0) & (warped > -1001.0)
    if inside.sum() < 100:
        return 0.0
    a, b = np.clip(sitk.GetArrayViewFromImage(fixed)[inside], -700, 500), np.clip(warped[inside], -700, 500)
    if a.std() < 1e-3 or b.std() < 1e-3:
        return 0.0
    return float(np.corrcoef(a, b)[0, 1])


def register(fixed, moving, start=None, search=True, roi=None, affine=False, deformable=False,
             quality="standard", progress=None):
    """Registers the moving CT to the fixed CT.

    start: 4x4 matrix (LPS, fixed to moving) of the current alignment, or None
    search: look for the best initial position; if False the registration starts from start
    roi: (low, high) limits in LPS of the region of interest of the fixed CT, or None for the whole CT
    progress: function(percent, message) that returns False to cancel
    """
    profile = QUALITY_PROFILES[quality]
    began = time.time()
    state = {"percent": 0, "message": "", "cancelled": False, "last": 0.0}

    def tick(process=None, raise_cancel=False):
        # Exceptions cannot cross the SimpleITK callbacks: the iterations are only told to stop
        if progress and not state["cancelled"] and time.time() - state["last"] > 0.1:
            state["last"] = time.time()
            state["cancelled"] = progress(state["percent"], state["message"]) is False
        if state["cancelled"]:
            if process is not None:
                process.Abort()
            if raise_cancel:
                raise RegistrationCancelled()

    def stage(percent, message):
        state.update(percent=percent, message=message, last=0.0)
        tick(raise_cancel=True)

    if roi is not None:
        fixed_low, fixed_high = _bounds(fixed)
        roi = (np.maximum(np.asarray(roi[0], float), fixed_low), np.minimum(np.asarray(roi[1], float), fixed_high))
        if np.any(roi[1] - roi[0] < MIN_ROI_SIZE):
            raise ValueError(f"The region of interest (ROI) must cover at least {MIN_ROI_SIZE:.0f} mm of the "
                             "current CT in every direction.")
    start = np.eye(4) if start is None else np.asarray(start, dtype=float)

    # 1. Initial position
    if search:
        stage(5, "Looking for the initial position...")
        fixed_search, moving_search = (_patientOnly(_workingImage(ct, SEARCH_SPACING))[0] for ct in (fixed, moving))
        matrix = _initialSearch(fixed_search, moving_search)
    else:
        matrix = start

    # 2. Rigid registration of the whole patient
    stage(15, "Preparing the CTs...")
    spacing = profile["spacing"]
    fixed_work, fixed_mask = _patientOnly(_workingImage(fixed, spacing))
    tick(raise_cancel=True)
    moving_work, _ = _patientOnly(_workingImage(moving, spacing))
    stage(30, "Rigid registration...")
    if search or roi is None:
        center = np.mean(_bounds(fixed_work), axis=0)
        rigid, _ = _optimizeLinear(fixed_work, fixed_mask, moving_work, _centeredRigid(matrix, center),
                                   (4, 2, 1), (1.0, 0.3, 0.1), tick)
        matrix = _matrixFromTransform(rigid)

    # 3. Rigid refinement with the anatomy of the region of interest only
    region, region_mask, region_moving = fixed_work, fixed_mask, moving_work
    if roi is not None:
        stage(50, "Rigid registration of the region of interest...")
        roi_spacing = profile["roi_spacing"]
        region = _workingImage(fixed, roi_spacing, roi)
        region_mask = sitk.Resample(fixed_mask, region, sitk.Transform(), sitk.sitkNearestNeighbor, 0)
        if sitk.GetArrayViewFromImage(region_mask).sum() < 1000:
            raise ValueError("The region of interest (ROI) is outside of the patient in the current CT.")
        region = sitk.Mask(region, region_mask, AIR)
        region_moving, _ = _patientOnly(_workingImage(moving, roi_spacing))
        center = np.mean(_bounds(region), axis=0)
        rigid, _ = _optimizeLinear(region, region_mask, region_moving, _centeredRigid(matrix, center),
                                   (2, 1), (1.0, 0.5), tick)
        refined = _matrixFromTransform(rigid)
        # The refinement is discarded if it clearly worsens the match, e.g. when the region has too little anatomy
        before, after = (_similarity(region, region_mask, region_moving, _affineFromMatrix(m))
                         for m in (matrix, refined))
        if after >= before - 0.05:
            matrix = refined
    linear = matrix

    # 4. Affine
    if affine:
        stage(60, "Affine registration...")
        center = np.mean(_bounds(region), axis=0)
        initial = _affineFromMatrix(linear)
        centered = sitk.AffineTransform(3)
        centered.SetCenter(center.tolist())
        centered.SetMatrix(initial.GetMatrix())
        centered.SetTranslation((np.array(initial.TransformPoint(center.tolist())) - center).tolist())
        result, _ = _optimizeLinear(region, region_mask, region_moving, centered, (2, 1), (0.5, 0.2), tick)
        linear = _matrixFromTransform(result)

    stats = {"start_similarity": _similarity(region, region_mask, region_moving, _affineFromMatrix(start)),
             "linear_similarity": _similarity(region, region_mask, region_moving, _affineFromMatrix(linear))}

    # 5. Deformable
    field = None
    if deformable:
        stage(65, "Deformable registration...")
        fixed_def, mask_def = fixed_work, fixed_mask
        if roi is not None:
            # Slightly larger than the ROI, so that its borders are also registered
            box = (roi[0] - 4 * spacing, roi[1] + 4 * spacing)
            fixed_def = _workingImage(fixed, spacing, box)
            mask_def = sitk.Resample(fixed_mask, fixed_def, sitk.Transform(), sitk.sitkNearestNeighbor, 0)
            fixed_def = sitk.Mask(fixed_def, mask_def, AIR)
        warped = sitk.Resample(moving_work, fixed_def, _affineFromMatrix(linear), sitk.sitkLinear, -5000.0)
        # Where the moving CT has no data there is nothing to register: both images are made equal
        has_data = warped > -1001.0
        window = (sitk.sitkFloat32, -700.0, 500.0)
        fixed_def = sitk.Clamp(sitk.Mask(fixed_def, has_data, AIR), *window)
        warped = sitk.Clamp(sitk.Mask(warped, has_data, AIR), *window)
        field, jacobian = _withoutFolding(_optimizeField(fixed_def, warped, profile["iterations"], tick))
        stage(95, "Checking the deformation...")
        in_body = sitk.GetArrayFromImage(sitk.Resample(fixed_mask, field, sitk.Transform(),
                                                       sitk.sitkNearestNeighbor, 0)) > 0
        lengths = np.linalg.norm(sitk.GetArrayViewFromImage(field), axis=-1)[in_body]
        stats.update(max_displacement=float(lengths.max()), mean_displacement=float(lengths.mean()),
                     min_jacobian=float(jacobian[in_body].min()), max_jacobian=float(jacobian[in_body].max()))

    result = RegistrationResult(linear, field, stats)
    stats["final_similarity"] = (_similarity(region, region_mask, region_moving, result.transform())
                                 if deformable else stats["linear_similarity"])
    stats["seconds"] = time.time() - began
    return result
