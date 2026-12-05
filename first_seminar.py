import os
import matplotlib.pyplot as plt
import numpy as np

from PIL import Image
import matplotlib.image as mpimg
from scipy.fft import fft2, ifft2, fftshift, fft, ifft, ifftshift, dct, idct
import cv2
from math import log10, sqrt

import subprocess   # to run ffmpeg commands
from dahuffman import HuffmanCodec

import argparse     # to run the .py with inputs  

import pywt

FFMPEG_PATH = "C:/Users/adria/Downloads/ffmpeg-9.0.2/ffmpeg-9.0.2"

MAT8 = [[ 0,  1,  5,  6, 14, 15, 27, 28],
        [ 2,  4,  7, 13, 16, 26, 29, 42],
        [ 3,  8, 12, 17, 25, 30, 41, 43],
        [ 9, 11, 18, 24, 31, 40, 44, 53],
        [10, 19, 23, 32, 39, 45, 52, 54],
        [20, 22, 33, 38, 46, 51, 55, 60],
        [21, 34, 37, 47, 50, 56, 59, 61],
        [35, 36, 48, 49, 57, 58, 62, 63]
    ]

class ColorTranslator:

    def rgb_to_yuv(self, rgb_img):
        # yuv_img = rgb_img.copy()
        rgb_img = rgb_img.astype(np.float32) # more precision
        yuv_img = np.zeros_like(rgb_img)
        
        yuv_img[:,:,0] = 0.257 * rgb_img[:,:,0] + 0.504 * rgb_img[:,:,1] + 0.098 * rgb_img[:,:,2] + 16      # Y (luma)
        yuv_img[:,:,1] = -0.148 * rgb_img[:,:,0] - 0.291 * rgb_img[:,:,1] + 0.439 * rgb_img[:,:,2] + 128    # U (Cb)
        yuv_img[:,:,2] = 0.439 * rgb_img[:,:,0] - 0.368 * rgb_img[:,:,1] - 0.071 * rgb_img[:,:,2] + 128     # V (Cr)

        return yuv_img #np.clip(yuv_img, 0, 255).astype(np.uint8)

    def yuv_to_rgb(self, yuv_img):
        rgb_img = yuv_img.astype(np.float32)

        rgb_img[:,:,0] = 1.164 * (yuv_img[:,:,0] - 16) + 1.596 * (yuv_img[:,:,2] - 128)                                     # R
        rgb_img[:,:,1] = 1.164 * (yuv_img[:,:,0] - 16) - 0.813 * (yuv_img[:,:,2] - 128) - 0.391 * (yuv_img[:,:,1] - 128)    # G
        rgb_img[:,:,2] = 1.164 * (yuv_img[:,:,0] - 16) + 2.018 * (yuv_img[:,:,1] - 128)                                     # B

        return rgb_img #np.clip(rgb_img, 0, 255).astype(np.uint8)


    def blur_chroma(self, yuv_img): # own source, we did it at the Image Processing course!
    # 1. apply a 2D FFT to Cb and Cr channels
        Cb = yuv_img[:,:,1]
        fft_Cb = fft2(Cb)
        fft_shifted_Cb = fftshift(fft_Cb) # low freq at the center  
        Cr = yuv_img[:,:,2]
        fft_Cr = fft2(Cr)
        fft_shifted_Cr = fftshift(fft_Cr) # low freq at the center
    # 2. create the LPF: a black image with a white circle on the center
        center = (yuv_img.shape[1]//2, yuv_img.shape[0]//2)
        radius = 34     # this cotrols the cutoff frequency
        color = 1       # white
        thickness = -1  # paint the inside of the circle 
        im = np.zeros((yuv_img.shape[0], yuv_img.shape[1]), dtype=np.uint8)
        lpf = cv2.circle(im, center, radius, color, thickness)
    # 3. apply the LPF to both images:
        Cb_LPF = np.real(ifft2(ifftshift(fft_shifted_Cb * lpf)))

        Cr_LPF = np.real(ifft2(ifftshift(fft_shifted_Cr * lpf)))

    # 4. create the blurred image:
        blur_img = yuv_img.copy() # the Y (luma) channel will stay untouched
        blur_img[:,:,1] = Cb_LPF
        blur_img[:,:,2] = Cr_LPF

        return blur_img

    def blur_luma(self, yuv_img):
    # 1. apply a 2D FFT to Y channel
        Y_channel = yuv_img[:,:,0]
        fft_Y = fft2(Y_channel)
        fft_shifted_Y = fftshift(fft_Y) # low freq at the center  
    # 2. create the LPF: a black image with a white circle on the center
        center = (yuv_img.shape[1]//2, yuv_img.shape[0]//2) # (horizontal , vertical) coordiantes
        radius = 34     # this cotrols the cutoff frequency
        color = 1       # white
        thickness = -1  # paint the inside of the circle 
        im = np.zeros((yuv_img.shape[0], yuv_img.shape[1]), dtype=np.uint8)
        lpf = cv2.circle(im, center, radius, color, thickness)
    # 3. apply the LPF to both images:
        Y_lpf = np.real(ifft2(ifftshift(fft_shifted_Y * lpf)))

    # 4. create the blurred image:
        blur_img = yuv_img.copy() # the Cb and Cr channels will stay untouched
        blur_img[:,:,0] = Y_lpf

        return blur_img


    def ffmpeg_resize(self, factor, sws_falg=None): # https://artwilton.medium.com/running-ffmpeg-commands-from-a-python-script-676eaf2b2739 
        i = "Barns_grand_tetons"
        o = f"bicubic{factor}_{i}"
        command = [
            "ffmpeg",
            "-y",
            "-i", f"{i}.jpg",
            "-vf", f"scale=iw/{factor}:ih/{factor}", # resize the image by factor
        ]

        # If sws_flag is provided then:
        if sws_falg:
            command.extend(["-sws_flags", sws_falg])
            o = f"{sws_falg}{factor}_{i}"
            
        # Finally, append the output file
        command.append(f"{o}.jpg")

        if subprocess.run(command).returncode == 0:
            print ("FFmpeg Script Ran Successfully")
        else:
            print ("There was an error running your FFmpeg script")
        
        return

    def zigzag(self, mat8): # input a matrix of size 8x8
        # source code: https://www.geeksforgeeks.org/dsa/print-matrix-diagonal-pattern/ 
        n = len(mat8)
        if n != 8:
            print("Matrix size must be 8x8")
            return
        
        # mode - switch to derive up/down traversal
        # it - iterator count - increases until it
        # reaches n and then decreases
        mode = 0
        it = 0
        lower = 0

        ans = []

        # 2n-1 will be the number of diagonals
        for t in range(2 * n - 1):

            t1 = t

            if t1 >= n:
                mode += 1
                t1 = n - 1
                it -= 1
                lower += 1
            else:
                lower = 0
                it += 1

            for i in range(t1, lower - 1, -1):

                if (t1 + mode) % 2 == 0:
                    ans.append(mat8[i][t1 + lower - i])
                else:
                    ans.append(mat8[t1 + lower - i][i])

        # print(ans)
        return ans


    def inverse_zigzag(self, num_list):
        m = len(num_list)
        if m != 64:
            print("List must contain only 64 numbers")
            return

        n = int(np.sqrt(m))
        # mode - switch to derive up/down traversal
        # it - iterator count - increases until it
        # reaches n and then decreases
        mode = 0
        it = 0
        lower = 0

        mat8 = np.zeros((n, n), dtype=np.asarray(num_list).dtype) # changed from dtype=int
        idx = 0

        # a nxn matrix has 2n-1 diagonals
        for t in range(2 * n - 1):

            t1 = t

            if t1 >= n:
                mode += 1
                t1 = n - 1
                it -= 1
                lower += 1
            else:
                lower = 0
                it += 1

            for i in range(t1, lower - 1, -1):

                if (t1 + mode) % 2 == 0:
                    mat8[i][t1 + lower - i] = num_list[idx]
                    idx += 1
                else:
                    mat8[t1 + lower - i][i] = num_list[idx]
                    idx += 1

        # print(mat8)
        return mat8

class DCT8x8:

     # Standard JPEG luminance quantization table
    QY = np.array([
        [16, 11, 10, 16, 24, 40, 51, 61],
        [12, 12, 14, 19, 26, 58, 60, 55],
        [14, 13, 16, 24, 40, 57, 69, 56],
        [14, 17, 22, 29, 51, 87, 80, 62],
        [18, 22, 37, 56, 68, 109, 103, 77],
        [24, 35, 55, 64, 81, 104, 113, 92],
        [49, 64, 78, 87, 103, 121, 120, 101],
        [72, 92, 95, 98, 112, 100, 103, 99]
    ])

    def __init__(self, quality=50):
        if not 1<=quality<=100:
            raise ValueError("Quality must be between 1 and 100")
        
        self.quality = quality

        #compute the quantization scaling factor for JPEG
        #the objective is to multiply this scaling factor to our table to obtain a
        #new quantization table depending on the quality

        if quality < 50: # if quality is lower the scale is higher and therefore we have more zeros in the resulting encoded output
            scale = 5000 / quality
        else:
            scale = 200 - 2 * quality

         # generate the scaled quantization table for our quality
        self.Q = np.floor(
            (self.QY * scale + 50) / 100
        ).astype(int)

        self.Q = np.clip(self.Q, 1, 255)

        
    
    def encode(self, block):

        block = np.asarray(block, dtype=float) #we create an array with the 64 values of our 8x8 block

        if block.shape != (8, 8): #we check if the block is 8x8
            raise ValueError("Input must be an 8x8 block")
        
        block = block - 128 #subtraact 128 to move pixel values from [0, 255] to [-128, 127] -> we center the values arround zero

        #now we apply DCT-II-> first DCT along the vertical axis (axis=0) then along the horizontal axis (axis = 1)
        vertical_dct = dct(block, axis=0, norm="ortho")
        coefficients = dct(vertical_dct, axis=1, norm= "ortho")

        #Quantize->divide each coefficient by its corresponding quantization table value and round to the nearest integer
        # small coefficients may become zero, especially at high frequencies
        quantized = np.round(coefficients / self.Q)

        return quantized.astype(int) #return the quantized 64 coeficients of the dct
    
    def decode(self, quantized):

         
        quantized = np.asarray(quantized) # we convert the input coefficients to a NumPy array.
         
        if quantized.shape != (8, 8): # we check the dimensions are 8x8
            raise ValueError("Input must be an 8x8 block")
        
        #we now apply inverse quantization -> we multiply each quantized coefficient by the corresponding value in the quantization table to recover
        #an aproximation fo the original dct coefficents
        coefficients = quantized * self.Q
        vertical_idct = idct(coefficients, axis=0, norm="ortho")
        block = idct(vertical_idct, axis=1, norm= "ortho")

        # we undo the jpeg level shift by adding 128.
        block = block + 128

        #round the reconstructed pixel values to integers -> we clip the values from [0,255]
        return np.clip(np.round(block), 0, 255).astype(np.uint8)
    
    def run_length_encoder(self, num_list):
        encoded = []
        if len(num_list) == 0: # avoid IndexError if num_list is empty. 
            return encoded
        current_value = num_list[0]
        count= 0
        
        for value in num_list:
            value = value

            if value == current_value:
                count +=1
            else: 
                encoded.append((current_value, count))
                count= 1
                current_value = value
        
        encoded.append((current_value, count)) # we append the last value with its count

        return encoded
    
    def run_length_decoder(self, num_list):
        decoded = []    
        
        for value, count in num_list:
            decoded.extend ([value]*count) #extend adds all the elements of a list to another list one by one

        return decoded


    def huffman_encoder(self, rle_enc):
        codec = HuffmanCodec.from_data(rle_enc)
        return codec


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

    
def mini_jpeg(img, dct8x8, translator):

# 1. Y channel:
    yuv_img = translator.rgb_to_yuv(img)
    y_chan = yuv_img[:,:,0]
    h,w = y_chan.shape
# 2. we apply padding:
    # new img size:
    new_h = int(8 * np.ceil(h/8)) 
    new_w = int(8 * np.ceil(w/8))
    # padding:
    pad_h = new_h - h
    pad_w = new_w - w
    padded_y = np.pad(y_chan, ((0, pad_h), (0, pad_w)), mode='edge')
# 3. 8x8 blocks:
    rle_encoding = []
    for i in range(0, new_h, 8):
        for j in range(0, new_w, 8):
            block = padded_y[i:i+8, j:j+8]
            encoded_block = dct8x8.encode(block) # DCT quantized coefficients
            rle_list = dct8x8.run_length_encoder(translator.zigzag(encoded_block)) # list of tuples (value,repetitions)
            rle_encoding.append(rle_list)
    
# 4. Decode the RLE
    rle_decoded = []
    for rle_block in rle_encoding: # for each 8x8 block we have a list of its RLE
        rle_decoded.extend(dct8x8.run_length_decoder(rle_block))
# 5. Iterate over each 8x8 block (every 64 elements):
    decoded_img = np.zeros_like(padded_y, dtype=np.float32) # new image
    idx = 0
    for i in range(0, new_h, 8):
        for j in range(0, new_w, 8):
            block = translator.inverse_zigzag(rle_decoded[idx: idx+64]) # convert back to an 8x8 matrix
            idct = dct8x8.decode(block) # dequantization and IDCT
            decoded_img[i:i+8, j:j+8] = idct
            idx += 64
    unpadded_img = decoded_img[:h, :w] # reovered luma

# 6. Recover the RGB image
    yuv_img[:,:,0] = unpadded_img
    decoded_rgb_img = translator.yuv_to_rgb(yuv_img)

    return rle_encoding, decoded_rgb_img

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

if __name__ == "__main__":

    # Setup Argument Parser
    parser = argparse.ArgumentParser(description="Run a specific exercise")
    parser.add_argument("exercise", type=int, choices=[2, 3, 4, 5, 6, 7, 8, 9], help="Enter an exercise number from 2 to 9")
    args = parser.parse_args()

    translator = ColorTranslator()

    if args.exercise == 2:
        original_image = plt.imread("Barns_grand_tetons.jpg") # load the RGB image; range [0-255]

        # Convert image to YUV space and recover it to RGB again:
        yuv_result = translator.rgb_to_yuv(original_image)
        rgb_restored = translator.yuv_to_rgb(yuv_result)

        fig, axes = plt.subplots(2, 2, figsize=(15, 10))
        
        axes[0,0].imshow(original_image)
        axes[0,0].set_title("Original RGB")
        
        axes[0,1].imshow(np.clip(yuv_result, 0, 255).astype(np.uint8))
        axes[0,1].set_title("YUV Space (Visualized as RGB)")
        
        axes[1,0].imshow(np.clip(rgb_restored, 0, 255).astype(np.uint8))
        axes[1,0].set_title("Restored RGB")

        # visualize the quantization error (when clamping and casting to an integer):
        abs_error = np.abs(rgb_restored - original_image.astype(np.float32))
        mae = np.mean(abs_error, axis=-1) # mean absolute error of each pixel (mean over the last dimension)
        min_err = np.min(mae)
        max_err = np.max(mae)
        im = axes[1,1].imshow(mae/max_err, cmap='inferno')
        axes[1,1].set_title("Mean Absolute Error: |recovered - original|")
        fig.colorbar(im, ax=axes[1,1], fraction=0.046, pad=0.04)

        print(f"Minimum MAE: {min_err}")
        print(f"Maximum MAE: {max_err}")
        
        for ax in axes.flat:
            ax.axis('off')
            
        plt.show()


    elif args.exercise == 3:
        # Convert image to YUV space:
        original_image = plt.imread("Barns_grand_tetons.jpg") # load the RGB image; range [0-255]
        yuv_result = translator.rgb_to_yuv(original_image)

        fig2, axes2 = plt.subplots(1, 2, figsize=(15, 5))

        # 1. Show the luma blurred image:
        y_lpf_yuv = translator.blur_luma(yuv_result)
        y_lpf_rgb = translator.yuv_to_rgb(y_lpf_yuv)
        axes2[0].imshow(np.clip(y_lpf_rgb, 0, 255).astype(np.uint8))
        axes2[0].set_title("Luma Blurred")

        # 2. Show the chroma blurred image:
        Cb_Cr_lpf_yuv = translator.blur_chroma(yuv_result)
        Cb_Cr_lpf_rgb = translator.yuv_to_rgb(Cb_Cr_lpf_yuv)
        axes2[1].imshow(np.clip(Cb_Cr_lpf_rgb, 0, 255).astype(np.uint8))
        axes2[1].set_title("Chroma Blurred")

        for ax2 in axes2.flat:
            ax2.axis('off')
        
        plt.show()

    elif args.exercise == 4:
        # Default sws_falg = 'bicubic'
        translator.ffmpeg_resize(2) # resize image by 1/2
        translator.ffmpeg_resize(4) # resize image by 1/4
        translator.ffmpeg_resize(8) # resize image by 1/8

        # Compare with 'gauss':
        translator.ffmpeg_resize(2, 'gauss') # resize image by 1/2
        translator.ffmpeg_resize(8, 'gauss') # resize image by 1/8

    elif args.exercise == 5:
        # if we read that matrix with the zigzag pattern we will get
        # an ordered list of numbers from 0 to 63. 
        num_list = translator.zigzag(MAT8)
        print(num_list)
        mat = translator.inverse_zigzag(num_list)
        print(mat)
        
    elif args.exercise == 6:
        
        dct8x8 = DCT8x8(quality=100)
        print(f"quality = 100:\n {dct8x8.encode(MAT8)}")

        dct8x8 = DCT8x8(quality=50)
        print(f"quality = 50:\n {dct8x8.encode(MAT8)}")

    elif args.exercise == 7:
        block = [
            [45, -12,  8,  3,  0,  0,  0,  0],
            [-8,   6,  2,  0,  0,  0,  0,  0],
            [ 4,   2,  0,  0,  0,  0,  0,  0],
            [ 2,   0,  0,  0,  0,  0,  0,  0],
            [ 0,   0,  0,  0,  0,  0,  0,  0],
            [ 0,   0,  0,  0,  0,  0,  0,  0],
            [ 0,   0,  0,  0,  0,  0,  0,  0],
            [ 0,   0,  0,  0,  0,  0,  0,  0]
        ]
        num_list = translator.zigzag(block)
        dct8x8 = DCT8x8(quality=100)

        rle_list= dct8x8.run_length_encoder(num_list)
        print(rle_list)

        decoded_list = dct8x8.run_length_decoder(rle_list)
        print(decoded_list)

        codec = dct8x8.huffman_encoder(rle_list)
        print(codec.print_code_table())
        encoded_list = codec.encode(rle_list)
        cadena_bits = ''.join(format(byte, '08b') for byte in encoded_list)
        print(f"Bits comprimidos ({len(cadena_bits)} bits): {cadena_bits}")
        
    elif args.exercise == 8:
        original_image = plt.imread("Barns_grand_tetons.jpg") # load the RGB image; range [0-255] 
        psnr_original = PSNR(original_image, original_image)
        size_original = os.path.getsize("Barns_grand_tetons.jpg")

        dct8x8 = DCT8x8(quality=100)
        rle_code_100, decoded_img_100 = mini_jpeg(original_image, dct8x8, translator)
        img_100 = np.clip(decoded_img_100, 0, 255).astype(np.uint8)
        psnr_100 = PSNR(original_image, img_100)
        plt.imsave('Seminar1/ex8/ex8_q100.png', img_100)
        size_100 = os.path.getsize("Seminar1/ex8/ex8_q100.png")

        dct8x8 = DCT8x8(quality=50)
        rle_code_50, decoded_img_50 = mini_jpeg(original_image, dct8x8, translator)
        img_50 = np.clip(decoded_img_50, 0, 255).astype(np.uint8)
        psnr_50 = PSNR(original_image, img_50)
        plt.imsave('Seminar1/ex8/ex8_q50.png', img_50)
        size_50 = os.path.getsize("Seminar1/ex8/ex8_q50.png")

        dct8x8 = DCT8x8(quality=25)
        rle_code_25, decoded_img_25 = mini_jpeg(original_image, dct8x8, translator)
        img_25 = np.clip(decoded_img_25, 0, 255).astype(np.uint8)
        psnr_25 = PSNR(original_image, img_25)
        plt.imsave('Seminar1/ex8/ex8_q25.png', img_25)
        size_25 = os.path.getsize("Seminar1/ex8/ex8_q25.png")

        dct8x8 = DCT8x8(quality=1)
        rle_code_1, decoded_img_1 = mini_jpeg(original_image, dct8x8, translator)
        img_1 = np.clip(decoded_img_1, 0, 255).astype(np.uint8)
        psnr_1 = PSNR(original_image, img_1)
        plt.imsave('Seminar1/ex8/ex8_q1.png', img_1)
        size_1 = os.path.getsize("Seminar1/ex8/ex8_q1.png")

        fig, axes = plt.subplots(2, 2, figsize=(12, 6))
        
        # Plot original image
        axes[0, 0].imshow(original_image)
        axes[0, 0].set_title(f'Original Image (RGB)\nPSNR:{psnr_original:.2f} - SIZE:{size_original} bytes ')
        axes[0, 0].axis('off')
        
        # Plot decoded image 
        axes[0, 1].imshow(img_100)
        axes[0, 1].set_title(f'Decoded Image Q=100 (RGB)\nPSNR:{psnr_100:.2f} - SIZE:{size_100} bytes')
        axes[0, 1].axis('off')

        # # Plot decoded image 
        # axes[1, 0].imshow(img_50)
        # axes[1, 0].set_title(f'Decoded Image Q=50 (RGB)\nPSNR:{psnr_50:.2f} - SIZE:{size_50} bytes')
        # axes[1, 0].axis('off')

        axes[1, 0].imshow(img_25)
        axes[1, 0].set_title(f'Decoded Image Q=25 (RGB)\nPSNR:{psnr_25:.2f} - SIZE:{size_25} bytes')
        axes[1, 0].axis('off')

        # Plot decoded image 
        axes[1, 1].imshow(img_1)
        axes[1, 1].set_title(f'Decoded Image Q=1 (RGB)\nPSNR:{psnr_1:.2f} - SIZE:{size_1} bytes')
        axes[1, 1].axis('off')


        plt.tight_layout()
        plt.show()
        
    elif args.exercise == 9:

        dwt = DWT()
        original_img = plt.imread("Barns_grand_tetons.jpg") # load the RGB image; range [0-255] 
        reconstructed_img = dwt.encoder_decoder(original_img)

        # read from ex9/:
        # street.png, street_q28_jpg.jpg and street_q28_jp2.jp2
        # plot them togheter with their file size

        folder = "Seminar1/ex9"
        files = [
            ("Original", "parrots.png"),
            ("JPEG (q=31)", "parrots_q31_jpg.jpg"),
            ("JPEG2000 (same size)", "parrots_q31_jp2.jp2"),
        ]

        fig, axes = plt.subplots(1, 3, figsize=(15, 5))

        for ax, (label, filename) in zip(axes, files):
            path = os.path.join(folder, filename)
            img = Image.open(path)
            size_kb = os.path.getsize(path) / 1024 # to match Windows prperties window units, kibibytes (KiB)

            ax.imshow(img)
            ax.set_title(f"{label}\n{filename}\n{size_kb:.2f} KB ({os.path.getsize(path):,} bytes)")
            ax.axis("off")

        plt.tight_layout()
        plt.show()


        # Commands used in FFmpeg found here:
        # https://video.stackexchange.com/questions/12249/lossy-output-with-ffmpeg-jpeg-2000
        # https://gist.github.com/simonespa/724ac17b234dc998a1599a469df90b27