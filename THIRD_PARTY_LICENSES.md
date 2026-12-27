# Third-party licences

Bunker-Narrator itself is licensed under the [Apache License 2.0](LICENSE). This repository contains no
third-party code: the parts below are installed or downloaded separately and keep their own licences.
Each Python package brings its full licence text in its `*.dist-info` directory, also in the Docker
image.

## Voice model: non-commercial

| Part | Licence |
|---|---|
| [Silero](https://github.com/snakers4/silero-models) voice model `v5_6_ru` | CC BY-NC 4.0 according to its README |

The app downloads the model from its authors on the first start; it is neither in this repository nor
in the image. The Apache licence of Bunker-Narrator does not extend to it: **for commercial use, replace
the voice model or get a licence from its authors.**

## Python packages of the app

| Licence | Packages |
|---|---|
| Apache-2.0 | anthropic, openai, opentelemetry-api, python-multipart |
| Apache-2.0 or BSD-3-Clause | cryptography |
| Apache-2.0 or MIT | sniffio |
| BSD-3-Clause | click, fsspec, httpcore2, httpx2, idna, itsdangerous, Jinja2, MarkupSafe, pycparser, python-dotenv, soundfile, starlette, uvicorn |
| MIT, MIT-0 | annotated-doc, annotated-types, anyio, cffi, docstring_parser, fastapi, filelock, h11, jiter, pydantic, pydantic_core, setuptools, truststore, typing-inspection |
| MIT-CMU | pillow |
| PSF-2.0 | typing_extensions |
| BSD-3-Clause and other permissive licences | numpy, torch |
| BSD-3-Clause; GPL-2.0 for the binary wheels | pillow-heif |

## Copyleft libraries inside binary wheels

| Library | Comes with | Licence |
|---|---|---|
| [x265](https://bitbucket.org/multicoreware/x265_git) | pillow-heif | GPL-2.0-or-later |
| [libheif](https://github.com/strukturag/libheif), [libde265](https://github.com/strukturag/libde265) | pillow-heif | LGPL-3.0 |
| [libsndfile](https://github.com/libsndfile/libsndfile) with mpg123 and LAME | soundfile | LGPL-2.1 |

This does not change the licence of the source code in this repository. A built Docker image contains
these libraries, so whoever passes an image on must also follow the GPL and the LGPL for it. The exact
versions and links to their sources are in `LICENSES_bundled.txt` of pillow-heif.

## Tools

| Tool | Licence |
|---|---|
| Python | PSF-2.0 |
| pytest, ruff (development only) | MIT |
| Debian packages in the base image `python:3.14-slim` | various, see `/usr/share/doc/*/copyright` in the image |
