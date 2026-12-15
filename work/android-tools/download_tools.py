from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import urllib.request
import json
import zipfile
import hashlib

BASE = Path(__file__).resolve().parent

def fetch(name, url):
    path = BASE / name
    if not path.exists():
        print('Downloading', name, flush=True)
        with urllib.request.urlopen(url, timeout=120) as response, path.with_suffix(path.suffix + '.part').open('wb') as target:
            while block := response.read(1024 * 1024):
                target.write(block)
        path.with_suffix(path.suffix + '.part').replace(path)
    print(name, path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest(), flush=True)
    return path

zulu = json.loads((BASE / 'zulu.json').read_text())
jdk = next(x for x in zulu if '-ca-jdk' in x['name'])
jobs = [
    ('jdk.zip', jdk['download_url']),
    ('gradle.zip', 'https://services.gradle.org/distributions/gradle-8.9-bin.zip'),
    ('platform35.zip', 'https://dl.google.com/android/repository/platform-35_r02.zip'),
    ('build-tools35.zip', 'https://dl.google.com/android/repository/build-tools_r35_windows.zip'),
    ('litert-api.pom', 'https://dl.google.com/dl/android/maven2/com/google/ai/edge/litert/litert-api/2.3.2/litert-api-2.3.2.pom'),
]
for package in ['tflite', 'flatbuffers']:
    metadata = json.load(urllib.request.urlopen(f'https://pypi.org/pypi/{package}/json'))
    wheel = next(x for x in metadata['urls'] if x['filename'].endswith('.whl'))
    jobs.append((package + '.whl', wheel['url']))

with ThreadPoolExecutor(max_workers=5) as pool:
    results = list(pool.map(lambda job: fetch(*job), jobs))

sdk = BASE / 'sdk'
for name, target in [
    ('jdk.zip', BASE / 'jdk'),
    ('gradle.zip', BASE / 'gradle'),
    ('platform35.zip', sdk / 'platforms'),
    ('build-tools35.zip', sdk / 'build-tools'),
    ('tflite.whl', BASE / 'python-deps'),
    ('flatbuffers.whl', BASE / 'python-deps'),
]:
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(BASE / name) as archive:
        archive.extractall(target)
    print('Extracted', name, 'to', target, flush=True)

print((BASE / 'litert-api.pom').read_text(), flush=True)
