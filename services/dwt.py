"""Discrete wavelet transform (DWT) encoder/decoder."""

import matplotlib.pyplot as plt
import numpy as np
import pywt


# https://pywavelets.readthedocs.io/en/latest/
class DWT:
    def encoder_decoder(self, rgb_img):
        # Wavelet transform of image, and plot approximation and details
        titles = ['Approximation (LL)', ' Horizontal detail (LH)',
                'Vertical detail (HL)', 'Diagonal detail (HH)', 'Reconstructed']

        # 1. Convert rgb_img to grayscale
        if rgb_img.ndim == 3 and rgb_img.shape[2] >= 3:
            gray_img = np.mean(rgb_img[..., :3], -1) # https://stackoverflow.com/questions/12201577/how-can-i-convert-an-rgb-image-into-grayscale-in-python
        else:
            gray_img = rgb_img.copy()

        
        # 2. Encode
        coeffs2 = pywt.dwt2(gray_img, 'bior1.3') # , axes=(0, 1) to apply the wavelet trasform separately on each channel
        LL, (LH, HL, HH) = coeffs2

        # 3. Decode
        reconstructed_img = pywt.idwt2(coeffs2, 'bior1.3') 

        # 4. Plot subbands + decoded image
        fig, axes = plt.subplots(2, 3, figsize=(12, 8))
        images = [LL, LH, HL, HH, reconstructed_img]

        for ax, img, title in zip(axes.flat, images, titles):
            ax.imshow(img, interpolation="nearest", cmap=plt.cm.gray)
            ax.set_title(title, fontsize=11)
            ax.set_xticks([])
            ax.set_yticks([])

        # Hide the empty 6th subplot
        axes[1, 2].axis("off")

        fig.tight_layout()
        plt.show()
        return reconstructed_img