#!/bin/bash -e
# pi-gen: start from the rootfs of the previous stage (stage2 = Lite).
# SPDX-License-Identifier: Apache-2.0
if [ ! -d "${ROOTFS_DIR}" ]; then
	copy_previous
fi
