FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    BUNKER_DATA_DIR=/data

WORKDIR /srv

# The base image comes without compiled modules, and nothing is compiled at run time (see above), so
# every start of Python, also that of each health check, would compile the standard library again.
RUN python -m compileall -q -x site-packages "$(python -c 'import sysconfig; print(sysconfig.get_path("stdlib"))')"

# Dependencies first, so a code change does not reinstall them.
COPY pyproject.toml .
# PyPI has torch for Linux only with CUDA, which is several gigabytes, so torch comes from its own
# index. sympy and networkx are only needed to compile models; the headers and the test programs of
# torch are not needed at all.
RUN python -c "import tomllib; print(*tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies'], sep='\n')" > /tmp/requirements.txt \
    && grep '^torch' /tmp/requirements.txt > /tmp/torch.txt \
    && pip install -r /tmp/torch.txt --index-url https://download.pytorch.org/whl/cpu \
    && pip install -r /tmp/requirements.txt \
    && pip uninstall --yes sympy mpmath networkx \
    && cd "$(python -c 'import torch; print(torch.__path__[0])')" \
    && rm -r /tmp/*.txt include test \
    && find bin -type f ! -name torch_shm_manager -delete

RUN useradd --system --uid 10001 bunker \
    && mkdir /data \
    && chown bunker /data

COPY LICENSE NOTICE THIRD_PARTY_LICENSES.md ./
COPY app/ app/
RUN python -m compileall -q app

USER bunker
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]

# Without the timeout an open download would hold up a stop until Docker kills the container.
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000", \
    "--timeout-graceful-shutdown", "3"]
