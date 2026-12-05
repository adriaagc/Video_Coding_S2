"""8x8 DCT + quantisation, run-length coding and Huffman coding (JPEG-style)."""

import numpy as np
from dahuffman import HuffmanCodec
from scipy.fft import dct, idct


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