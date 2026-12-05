# AI Attack & Stress Testing Report

To test the robustness of our Video Coding API, we acted as an attacker and ran several stress tests and edge-case inputs against the running Docker containers. Below is a summary of each attack, what we expected to break, what actually happened, and whether the attack succeeded.

## Summary of Results

| # | Attack | Target Endpoint | Result | Status |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Huge File Upload (1.2 GB) | `/image/chroma` | `curl: (52) Empty reply from server` (OOM / connection drop) | **Successful** |
| 2 | Concurrency Flood (100 requests) | `/battle` + `/image/resize` | All 100 returned `200`, but `/image/resize` froze until they finished | **Partially successful** (DoS) |
| 3 | `Infinity` Float Input | `/battle` (`target_size_kb=inf`) | `500 Internal Server Error` | **Successful** |
| 4 | Solid-Color Image (Zero MSE) | `/jpeg/encode` (`quality=100`) | `200 OK` (`psnr_db: 100.0`) | **Not successful** |
| 5 | Corrupt / Non-Image File | `/image/chroma` & `/image/resize` | `400 Bad Request` on both | **Not successful** |

---

## Detailed Attack Results

### 1. Huge File Upload (1.2 GB)
- **What we tested:** After a 600 MB file raised memory usage to `480.8 MiB / 1 GiB (46.95%)` and still returned `400 Bad Request`, we generated a 1.2 GB dummy file (`huge.bin`) filled with null bytes and uploaded it to `POST /image/chroma?mode=4:2:0`.
- **Expected result (attacker perspective):** Since the endpoint reads the entire upload into memory (`file.file.read()`) and the `api` container has a `1 GiB` memory limit, we expected the container to exhaust its memory/tmpfs budget and drop the connection or get OOM-killed by Docker.
- **Our result:** After sending `HTTP/1.1 100 Continue`, the server returned `curl: (52) Empty reply from server` instead of a normal HTTP response.
- **Conclusion:** **Successful.** Because there is no upload size limit and `file.file.read()` pulls large payloads into memory/tmpfs against the `1 GiB` container limit, uploading a 1.2 GB file caused the server to drop the connection with an empty reply.
---

### 2. Concurrency Flood (100 Requests at Once)
* **What we tested:** Sent 100 simultaneous `POST /battle` requests using a Python thread pool while sending an external `POST /image/resize` request at the same time.
* **Expected result (attacker perspective):** Overload the single-threaded `worker.sh` polling loop in the `ffmpeg` container, causing timeouts, crashes, or freezing the service for other users.
* **Our result:** All 100 `/battle` requests eventually finished and returned `200 OK`. However, the external `/image/resize` request sent during the flood **froze completely** and only returned after all 100 queued requests finished.
* **Conclusion:** **Partially successful.** The server did not crash or drop requests, so it handled the load without failing, but an attacker can still cause a temporary Denial of Service (freezing other users' FFmpeg-based requests) because `worker.sh` processes only one job at a time.

---

### 3. `Infinity` Float Input (`target_size_kb=inf`)
* **What we tested:** Sent `POST /battle` with `parrots.png` and `target_size_kb=inf`.
* **Expected result (attacker perspective):** Because Python considers `float("inf") > 0` to be `True`, it bypasses Pydantic's `gt=0` validation and crashes when converting `int(target_size_kb * 1024)` with an unhandled `OverflowError` (`500 Internal Server Error`).
* **Our result:** The API returned **`HTTP/1.1 500 Internal Server Error`** (`Internal Server Error`).
* **Conclusion:** **Successful.** The attack crashed the endpoint with an unhandled 500 error. This could be fixed by adding `allow_inf_nan=False` (or an upper bound like `le=...`) to `target_size_kb`.

---

### 4. Solid-Color Image (Zero-Error PSNR)
* **What we tested:** Created a solid black 64×64 PNG (`black.png`) and sent it to `POST /jpeg/encode?quality=100`.
* **Expected result (attacker perspective):** A flat image can be reconstructed with zero error ($\text{MSE} = 0$), which often makes PSNR equal `Infinity`. Since standard JSON cannot serialize `Infinity`, we expected an unhandled `500 Internal Server Error`.
* **Our result:** The API returned **`HTTP/1.1 200 OK`** with:
  ```json
  {"original_size_bytes":91,"encoded_size_bytes":24,"psnr_db":100.0}
  ```
* **Conclusion:** **Not successful.** Our `PSNR` function already handles zero MSE safely by returning `100.0` dB instead of `inf`, so the JSON response serialized cleanly.

---

### 5. Corrupt / Fake Image File
* **What we tested:** Created a plain-text file named `fake.jpg` (`"this is definitely not an image"`) and sent it to both `POST /image/chroma` and `POST /image/resize`.
* **Expected result (attacker perspective):** While `/image/chroma` validates the image first, we expected `/image/resize` to pass the garbage bytes straight to FFmpeg and fail with a `500 Internal Server Error` instead of a `400 Bad Request`.
* **Our result:** Both endpoints returned **`HTTP/1.1 400 Bad Request`**. `/image/chroma` returned `{"detail":"Invalid image file"}`, and `/image/resize` returned `{"detail":"FFmpeg could not resize this file: ... Invalid data found when processing input"}`.
* **Conclusion:** **Not successful.** Both endpoints handled the corrupt file gracefully with a `400` status code instead of crashing. *(Minor note: `/image/resize` includes the internal container path `/media/jobs/.../input` in its error detail, which could be cleaned up in the future so internal paths are not exposed.)*