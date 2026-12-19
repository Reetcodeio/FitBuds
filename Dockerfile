# FitBuds API image with the packaged 3.35M-record food catalog.
#
# Stage "catalog" downloads the pinned r7 source release over HTTPS, checks the
# ZIP's SHA-256, streams out only FitBuds/data/catalog-starter.sqlite3 and checks
# that file's size, SHA-256 and SQLite header. Nothing else from the release
# reaches the final image. The runtime stage is the existing image unchanged,
# plus one COPY of the verified file and one build-time check.
#
# Works with BuildKit and the classic builder (no heredocs or ADD --checksum).

FROM python:3.12-slim AS catalog
WORKDIR /build
RUN printf '%s\n' \
    'import hashlib, os, stat, sys, time, urllib.request, zipfile' \
    'URL = "https://github.com/Reetcodeio/FitBuds/releases/download/r7-fixed-20261202/FitBuds-r7-fixed-20261202-source.zip"' \
    'ZIP_SHA256 = "2778896689cfb07c88da33671543571cc45024b753c12d9e0982a801844b7847"' \
    'MEMBER = "FitBuds/data/catalog-starter.sqlite3"' \
    'DB_SHA256 = "a4c9e28b900ae84ac542e70437ef8360996641fa9461f08ccc90a8839fe60704"' \
    'DB_SIZE = 926756864' \
    'ZIP_PATH = "/build/source.zip"' \
    'OUT_DIR = "/out"' \
    'OUT = OUT_DIR + "/catalog-starter.sqlite3"' \
    'CHUNK = 1 << 20' \
    '' \
    'def fail(message):' \
    '    sys.exit("catalog build: " + message)' \
    '' \
    'def download():' \
    '    for attempt in (1, 2, 3):' \
    '        digest = hashlib.sha256()' \
    '        try:' \
    '            request = urllib.request.Request(URL, headers={"User-Agent": "fitbuds-image-build"})' \
    '            with urllib.request.urlopen(request, timeout=120) as response, open(ZIP_PATH, "wb") as out:' \
    '                if not response.geturl().startswith("https://"):' \
    '                    fail("the download was redirected away from HTTPS")' \
    '                while True:' \
    '                    chunk = response.read(CHUNK)' \
    '                    if not chunk:' \
    '                        break' \
    '                    digest.update(chunk)' \
    '                    out.write(chunk)' \
    '        except OSError as exc:' \
    '            print("download attempt %d failed: %s" % (attempt, exc), file=sys.stderr)' \
    '            time.sleep(10 * attempt)' \
    '            continue' \
    '        if digest.hexdigest() != ZIP_SHA256:' \
    '            fail("release ZIP SHA-256 is " + digest.hexdigest() + ", expected " + ZIP_SHA256)' \
    '        return' \
    '    fail("could not download the release ZIP after 3 attempts")' \
    '' \
    'def extract():' \
    '    with zipfile.ZipFile(ZIP_PATH) as archive:' \
    '        matches = [info for info in archive.infolist() if info.filename == MEMBER]' \
    '        if len(matches) != 1:' \
    '            fail("expected exactly one " + MEMBER + " in the ZIP, found %d" % len(matches))' \
    '        info = matches[0]' \
    '        mode = info.external_attr >> 16' \
    '        if info.is_dir() or stat.S_ISLNK(mode) or (mode and not stat.S_ISREG(mode)):' \
    '            fail(MEMBER + " is not a regular file")' \
    '        if info.file_size != DB_SIZE:' \
    '            fail("catalog size in the ZIP is %d, expected %d" % (info.file_size, DB_SIZE))' \
    '        os.makedirs(OUT_DIR, exist_ok=True)' \
    '        digest, size = hashlib.sha256(), 0' \
    '        with archive.open(info) as source, open(OUT, "xb") as out:' \
    '            while True:' \
    '                chunk = source.read(CHUNK)' \
    '                if not chunk:' \
    '                    break' \
    '                digest.update(chunk)' \
    '                out.write(chunk)' \
    '                size += len(chunk)' \
    '    os.remove(ZIP_PATH)' \
    '    if size != DB_SIZE or digest.hexdigest() != DB_SHA256:' \
    '        os.remove(OUT)' \
    '        fail("extracted catalog SHA-256 is " + digest.hexdigest() + " (%d bytes), expected " % size + DB_SHA256)' \
    '    with open(OUT, "rb") as db:' \
    '        header = db.read(100)' \
    '    if header[:16] != b"SQLite format 3\x00":' \
    '        fail("extracted file is not an SQLite database")' \
    '    if header[18] == 2 or header[19] == 2:' \
    '        fail("catalog is in WAL mode; a read-only container cannot open it without -wal/-shm files")' \
    '    os.chmod(OUT, 0o444)' \
    '    print("catalog verified: %d bytes, sha256 %s" % (size, DB_SHA256))' \
    '' \
    'download()' \
    'extract()' \
    > fetch_catalog.py \
 && python -I fetch_catalog.py \
 && rm fetch_catalog.py

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_ENV=production RECOGNIZER=off
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr \
 && rm -rf /var/lib/apt/lists/*
COPY --from=catalog /out/catalog-starter.sqlite3 data/catalog-starter.sqlite3
COPY api api
COPY scripts scripts
COPY data data
COPY ml/labels.json ml/labels.json
COPY addons_web addons_web
COPY preview preview
COPY deploy/supabase-ca.crt deploy/supabase-ca.crt
# Fails the build if a later COPY replaced the verified catalog.
RUN python -I -c "import hashlib, sys; h = hashlib.sha256(); f = open('data/catalog-starter.sqlite3', 'rb'); [h.update(b) for b in iter(lambda: f.read(1 << 20), b'')]; sys.exit(0 if h.hexdigest() == 'a4c9e28b900ae84ac542e70437ef8360996641fa9461f08ccc90a8839fe60704' else 'data/catalog-starter.sqlite3 changed after the verified copy')"
USER 10001:10001
CMD ["sh", "-c", "exec uvicorn api.tracker:app --host 0.0.0.0 --port \"${PORT:-8000}\" --workers 1 --no-access-log"]
