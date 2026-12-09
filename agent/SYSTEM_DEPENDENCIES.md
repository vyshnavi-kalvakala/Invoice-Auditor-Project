
## Required System Dependencies

## Installation on Ubuntu/Debian Linux

sudo apt update
sudo apt install tesseract-ocr tesseract-ocr-eng poppler-utils
sudo apt install tesseract-ocr-spa tesseract-ocr-deu


## Verify Installation

tesseract --version
tesseract --list-langs
pdftoppm -v

Ensure the required Tesseract language packs are installed and both executables are available on `PATH`.

**Note:** System dependencies must be included in the deployment container. Installing Python requirements alone does not install Tesseract or Poppler.