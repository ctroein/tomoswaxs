"""Projection-derived GPU volume rays, including VTK's per-eye stereo shear."""

RAY_DIRECTION_MARKER = '//VTK::ComputeRayDirection::Dec'

# Keep the parallel-camera uniform: other parts of VTK's generated shader use
# it even though the ray calculation below handles both projection modes.
PROJECTION_RAY_DIRECTION = '''
uniform vec3 in_projectionDirection;
vec3 computeRayDirection()
{
  vec2 ndc = 2.0 * (gl_FragCoord.xy - in_windowLowerLeftCorner)
                     * in_inverseWindowSize - 1.0;
  vec4 nearEye = in_inverseProjectionMatrix * vec4(ndc, -1.0, 1.0);
  // Use an interior depth rather than the far plane, whose homogeneous w can
  // approach zero for large clipping ranges.
  vec4 interiorEye = in_inverseProjectionMatrix * vec4(ndc, 0.5, 1.0);
  vec3 direction = interiorEye.xyz / interiorEye.w - nearEye.xyz / nearEye.w;
  // Transform a direction (w=0) to dataset space, avoiding cancellation of
  // large world-space translations. The per-eye shift is already in the
  // inverse projection, unlike the central camera position/direction.
  return normalize((in_inverseVolumeMatrix[0] * in_inverseModelViewMatrix
                    * vec4(direction, 0.0)).xyz);
}
'''


def install_volume_ray_correction(volume):
    """Replace VTK's ray-direction declaration before its shader substitutions.

    This applies to the GPU path of vtkSmartVolumeMapper. VTK retains volume
    sampling, clipping and depth peeling; CPU rendering ignores this property.
    Shader compilation errors are reported through VTK's normal error handling.
    """
    volume.GetShaderProperty().AddFragmentShaderReplacement(
        RAY_DIRECTION_MARKER, True, PROJECTION_RAY_DIRECTION, False)
