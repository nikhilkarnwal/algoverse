#!/usr/bin/env bash
# Enable NVIDIA hardware Vulkan on a Colab GPU runtime (verified on L4, driver 580.82.07).
# Colab ships the NVIDIA GL/Vulkan userspace in /usr/lib64-nvidia but registers neither the
# Vulkan ICD nor the NVIDIA EGL vendor, so Vulkan falls back to Mesa (software). The NVIDIA
# Vulkan driver initializes headless through EGL and fails without the EGL vendor file.
set -euo pipefail
mkdir -p /usr/share/vulkan/icd.d /usr/share/glvnd/egl_vendor.d
cat > /usr/share/vulkan/icd.d/nvidia_icd.json <<'J'
{"file_format_version":"1.0.1","ICD":{"library_path":"libGLX_nvidia.so.0","api_version":"1.4.312"}}
J
cat > /usr/share/glvnd/egl_vendor.d/10_nvidia.json <<'J'
{"file_format_version":"1.0.0","ICD":{"library_path":"libEGL_nvidia.so.0"}}
J
[ -e /dev/nvidia-modeset ] || mknod -m 666 /dev/nvidia-modeset c 195 254 || true
export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/nvidia_icd.json
vulkaninfo --summary 2>/dev/null | grep -E "deviceName|driverName" || { echo "NVIDIA Vulkan not available" >&2; exit 1; }
