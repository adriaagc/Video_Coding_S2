"""Colour-space conversion, chroma/luma blurring, ffmpeg resizing and zigzag helpers."""

import subprocess   # to run ffmpeg commands

import cv2
import numpy as np
from scipy.fft import fft2, fftshift, ifft2, ifftshift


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