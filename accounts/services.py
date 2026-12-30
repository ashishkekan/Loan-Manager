import os
import re
import subprocess
import tempfile


def extract_kyc_data(uploaded_file):
    """Best-effort local OCR for image uploads.

    This never marks a document verified. It only stores extracted candidate
    fields for a human reviewer. PDF/cloud OCR providers can replace this
    function without changing the KYC workflow.
    """
    suffix = os.path.splitext(uploaded_file.name)[1].lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}:
        return {
            "provider": "none",
            "text": "",
            "pan_candidates": [],
            "aadhaar_candidates": [],
        }
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix) as source:
            for chunk in uploaded_file.chunks():
                source.write(chunk)
            source.flush()
            result = subprocess.run(
                ["tesseract", source.name, "stdout", "--psm", "6"],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
        text = result.stdout or ""
    except (OSError, subprocess.SubprocessError):
        text = ""
    normalized = re.sub(r"[^A-Z0-9]", "", text.upper())
    pan = re.findall(r"[A-Z]{5}[0-9]{4}[A-Z]", normalized)
    aadhaar = re.findall(r"\d{12}", re.sub(r"\D", "", text))
    return {
        "provider": "tesseract",
        "text": text[:4000],
        "pan_candidates": pan[:5],
        "aadhaar_candidates": aadhaar[:5],
    }
