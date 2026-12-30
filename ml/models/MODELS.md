# The models the card reader runs

They come inside the `rapidocr` 3.10.0 wheel (`rapidocr/models/`), so nothing is downloaded at run time and no
model file is in this repository. `ml/tests/test_models.py` fails when a file is new, gone or changed.

| File | Used for | SHA-256 |
|---|---|---|
| `PP-OCRv6_det_small.onnx` | finding the lines of text | `090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f` |
| `PP-OCRv6_rec_small.onnx` | reading a line | `6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884` |
| `ch_ppocr_mobile_v2.0_cls_mobile.onnx` | nothing: the direction step is off (`use_cls`), since it turned clear numbers upside down | `e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c` |

**Licence: Apache-2.0** for all three, read on 24 Dec 2026 in `MODEL_LICENSES.md` inside the wheel, which lists the same
checksums. The weights are the PaddleOCR authors' (Baidu), converted to ONNX by the RapidOCR project.

**Source:** `https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/`, then `PP-OCRv6/det/`,
`PP-OCRv6/rec/` or `PP-OCRv4/cls/` and the file name (from `rapidocr/default_models.yaml`). The originals are
described at `https://huggingface.co/PaddlePaddle/PP-OCRv6_small_det_onnx` and
`https://huggingface.co/PaddlePaddle/PP-OCRv6_small_rec_onnx`.
