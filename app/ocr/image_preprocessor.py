from pathlib import Path
import cv2

def load_grayscale(image_path: Path):
    image = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Unable to read rendered image: {image_path}")
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

def preprocess_image(image_path: Path):
    gray = load_grayscale(image_path)
    denoised = cv2.fastNlMeansDenoising(
        gray, None, h=10, templateWindowSize=7, searchWindowSize=21)
    return cv2.adaptiveThreshold(
        denoised, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY, 31, 11)
