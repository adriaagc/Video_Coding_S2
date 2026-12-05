"""Mini-JPEG pipeline: luma-only DCT -> zigzag -> RLE and back."""

import numpy as np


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