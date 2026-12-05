"""Image-quality metrics."""

from math import log10, sqrt

import numpy as np


# https://www.geeksforgeeks.org/python/python-peak-signal-to-noise-ratio-psnr/ 
def PSNR(original, compressed):
    original = np.asarray(original, dtype=np.float64)
    compressed = np.asarray(compressed, dtype=np.float64)
    if original.shape != compressed.shape:
        raise ValueError("Images must have the same shape")

    mse = np.mean((original - compressed) ** 2)
    if(mse == 0):  # MSE is zero means no noise is present in the signal .
                  # Therefore PSNR have no importance.
        return 100
    max_pixel = 255.0
    psnr = 20 * log10(max_pixel / sqrt(mse))
    return psnr