# Fetchley
1. Deploy this folder to Railway (it uses the Dockerfile). Add a volume mounted at `/data`.
2. Set `FETCHLEY_KEY` to a long random string (letters and digits). Anyone with it can see your files.
3. Generate a public domain.
4. Upload page: `https://YOUR-DOMAIN/YOUR-KEY`
5. In claude.ai, add a custom connector: `https://YOUR-DOMAIN/YOUR-KEY/mcp`. It then works in the phone app.

Add a file type: write a reader in `readers.py` and register it in `READERS`.
Limits: 100 MB upload (`MAX_MB`), search is keyword-based, scanned PDFs have no OCR, `.class` files give strings only.

## Version 2 adds
docx, pptx, xlsx, odt/ods/odp, epub, ipynb; images (size only, incl. TGA); audio (length); NBT, .mcstructure, .schem, .litematic;
SQLite; tar, tar.gz, gz; apk, aar, war, vsix, whl (APK manifest and dex are not decoded). Legacy .doc/.xls are not supported.
