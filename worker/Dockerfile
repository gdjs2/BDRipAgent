FROM ghcr.io/astral-sh/uv:0.9.6 AS uv
FROM rust:1.88.0-slim-bookworm AS rust-toolchain

# Build the official stable CLI on the same Debian release as the runtime.
# Bookworm's handbrake-cli is 1.6.1; keep this release and checksum pinned together.
FROM debian:bookworm-slim AS handbrake-build
COPY --from=rust-toolchain /usr/local/cargo /usr/local/cargo
COPY --from=rust-toolchain /usr/local/rustup /usr/local/rustup
ENV CARGO_HOME=/usr/local/cargo RUSTUP_HOME=/usr/local/rustup PATH="/usr/local/cargo/bin:$PATH"
ARG HANDBRAKE_VERSION=1.11.2
ARG HANDBRAKE_SHA256=12b046350f2422dc28783ff94229aff4ba5fe5e683431e057355d36163b2593a
ARG HANDBRAKE_BUILD_JOBS=4
RUN apt-get update && apt-get install -y --no-install-recommends \
    autoconf automake build-essential cmake curl ca-certificates git \
    libass-dev libbz2-dev libfontconfig-dev libfreetype6-dev libfribidi-dev \
    libharfbuzz-dev libjansson-dev liblzma-dev libmp3lame-dev libnuma-dev \
    libogg-dev libopus-dev libsamplerate0-dev libspeex-dev libtheora-dev \
    libtool libtool-bin libturbojpeg0-dev libvorbis-dev libx264-dev libxml2-dev \
    libvpx-dev libssl-dev m4 make meson nasm ninja-build patch pkg-config python3 tar zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
RUN cargo install cargo-c --version 0.10.13 --locked
WORKDIR /build
RUN curl --fail --location --retry 3 \
    "https://github.com/HandBrake/HandBrake/releases/download/${HANDBRAKE_VERSION}/HandBrake-${HANDBRAKE_VERSION}-source.tar.bz2" \
    --output handbrake.tar.bz2 \
    && echo "${HANDBRAKE_SHA256}  handbrake.tar.bz2" | sha256sum --check --strict \
    && mkdir source && tar -xjf handbrake.tar.bz2 --strip-components=1 -C source \
    && rm handbrake.tar.bz2
WORKDIR /build/source
RUN ./configure --disable-gtk --enable-libdovi && make --directory=build --jobs=1 contrib.fetch
RUN make --directory=build --jobs="${HANDBRAKE_BUILD_JOBS}" \
    && install -D build/HandBrakeCLI /opt/handbrake/bin/HandBrakeCLI \
    && install -D COPYING /opt/handbrake/share/COPYING \
    && /opt/handbrake/bin/HandBrakeCLI --version

# Official headless Subtitle Edit; both architectures are pinned and verified.
FROM debian:bookworm-slim AS subtitleedit
ARG TARGETARCH
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN case "$TARGETARCH" in \
      amd64) asset=x64; checksum=54cc660132e6fed2c24eeca8e869a65b99ff5d3195ac34a962b7e749f1dede7a ;; \
      arm64) asset=ARM64; checksum=6316965ccbf9378468e939749ace34c7c8e1dabdfeede0d8f1c28be46b1674e5 ;; \
      *) exit 1 ;; \
    esac \
    && curl --fail --location --retry 3 \
      "https://github.com/SubtitleEdit/subtitleedit/releases/download/v5.2.0/SeConv-Linux-${asset}.tar.gz" \
      --output /tmp/seconv.tar.gz \
    && echo "$checksum  /tmp/seconv.tar.gz" | sha256sum --check --strict \
    && mkdir /opt/subtitleedit && tar -xzf /tmp/seconv.tar.gz -C /opt/subtitleedit \
    && rm /tmp/seconv.tar.gz

# Dedicated metrics binary: keep the existing media-tool FFmpeg unchanged.
FROM debian:bookworm-slim AS quality-tools
ARG FFMPEG_QUALITY_VERSION=8.0.1
ARG FFMPEG_QUALITY_SHA256=05ee0b03119b45c0bdb4df654b96802e909e0a752f72e4fe3794f487229e5a41
ARG VMAF_VERSION=3.0.0
ARG VMAF_SHA256=7178c4833639e6b989ecae73131d02f70735fdb3fc2c7d84bc36c9c3461d93b1
ARG QUALITY_BUILD_JOBS=4
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential ca-certificates curl meson nasm ninja-build pkg-config xxd xz-utils zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
RUN curl -fL --retry 3 "https://codeload.github.com/Netflix/vmaf/tar.gz/refs/tags/v${VMAF_VERSION}" -o vmaf.tar.gz \
    && echo "${VMAF_SHA256}  vmaf.tar.gz" | sha256sum -c --strict \
    && mkdir vmaf && tar -xzf vmaf.tar.gz -C vmaf --strip-components=1 \
    && meson setup vmaf/libvmaf/build vmaf/libvmaf --prefix=/opt/quality --libdir=lib \
       --buildtype=release --default-library=static -Denable_tests=false -Denable_docs=false \
    && ninja -C vmaf/libvmaf/build -j "${QUALITY_BUILD_JOBS}" install
RUN curl -fL --retry 3 "https://ffmpeg.org/releases/ffmpeg-${FFMPEG_QUALITY_VERSION}.tar.xz" -o ffmpeg.tar.xz \
    && echo "${FFMPEG_QUALITY_SHA256}  ffmpeg.tar.xz" | sha256sum -c --strict \
    && mkdir ffmpeg && tar -xJf ffmpeg.tar.xz -C ffmpeg --strip-components=1
WORKDIR /build/ffmpeg
RUN PKG_CONFIG_PATH=/opt/quality/lib/pkgconfig ./configure --prefix=/opt/quality \
    --disable-autodetect --disable-doc --disable-debug --disable-ffplay --disable-ffprobe \
    --enable-libvmaf --enable-zlib --pkg-config-flags=--static --extra-libs=-lstdc++ \
    && make -j "${QUALITY_BUILD_JOBS}" && make install \
    && /opt/quality/bin/ffmpeg -hide_banner -filters | grep -E 'libvmaf|xpsnr' \
    && /opt/quality/bin/ffmpeg -v error -f lavfi -i testsrc2=s=64x64:r=24 -frames:v 2 \
       -filter_complex '[0:v]split[r][d];[d][r]libvmaf' -f null - \
    && mkdir -p /opt/quality/licenses \
    && cp /build/vmaf/LICENSE /opt/quality/licenses/VMAF \
    && cp COPYING.LGPLv2.1 /opt/quality/licenses/FFmpeg

FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends \
    mkvtoolnix ffmpeg mediainfo fonts-liberation fonts-liberation2 fonts-dejavu-core \
    tesseract-ocr tesseract-ocr-all opencc libgomp1 ca-certificates git fonts-noto-core fonts-noto-cjk \
    libass9 libfontconfig1 libfreetype6 libfribidi0 libharfbuzz0b libjansson4 \
    liblzma5 libmp3lame0 libnuma1 libogg0 libopus0 libsamplerate0 libspeex1 \
    libtheora0 libturbojpeg0 libvorbis0a libvorbisenc2 libvpx7 libx264-164 libxml2 zlib1g \
    && rm -rf /var/lib/apt/lists/*
COPY --from=quality-tools /opt/quality /opt/quality
ENV QUALITY_FFMPEG_BIN=/opt/quality/bin/ffmpeg
COPY --from=subtitleedit /opt/subtitleedit /opt/subtitleedit
COPY --from=handbrake-build /opt/handbrake /opt/handbrake
COPY worker/handbrake_cli.py /usr/local/bin/HandBrakeCLI
RUN chmod 755 /usr/local/bin/HandBrakeCLI && HandBrakeCLI --version
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY shared shared
COPY backend backend
COPY worker worker
COPY agent agent
COPY profiles profiles
COPY config config
# Separate locked environments: CRF Studio needs PyAV 18, Sup2Sup needs PyAV <18.
ARG BDRIP_SCRIPTS_REV=529552b7b219f3fb9d7df8ce651c4e5fb265d484
ARG SUP2SUP_REV=608477404527f68d7c4764f694a01118b39c67ba
RUN git init /opt/crf-studio && git -C /opt/crf-studio remote add origin https://github.com/gdjs2/BDRip_Scripts.git && \
    git -C /opt/crf-studio fetch --depth 1 origin "$BDRIP_SCRIPTS_REV" && git -C /opt/crf-studio checkout FETCH_HEAD && \
    uv sync --frozen --no-dev --project /opt/crf-studio --python /usr/local/bin/python
# IMDb is shared with the application pin; the upstream release environment must
# receive transport fixes too. Keep the media tools' other locked dependencies.
RUN imdb_version="$(/app/.venv/bin/python -c 'from importlib.metadata import version; print(version("imdbinfo"))')" && \
    uv pip install --python /opt/crf-studio/.venv/bin/python "imdbinfo==$imdb_version"
RUN git init /opt/sup2sup && git -C /opt/sup2sup remote add origin https://github.com/gdjs2/Sup2Sup.git && \
    git -C /opt/sup2sup fetch --depth 1 origin "$SUP2SUP_REV" && git -C /opt/sup2sup checkout FETCH_HEAD && \
    uv sync --frozen --no-dev --project /opt/sup2sup --python /usr/local/bin/python
# Local CPU speech recognition stays separate from the media-tool Python environments.
RUN uv venv /opt/audio-review && uv pip install --python /opt/audio-review/bin/python faster-whisper==1.2.1
ARG APP_UID=1000
ARG APP_GID=1000
RUN test "$APP_UID" -gt 0 && test "$APP_GID" -gt 0 && \
    groupadd --non-unique --gid "$APP_GID" app && \
    useradd --non-unique --uid "$APP_UID" --gid "$APP_GID" --create-home app
ENV HOME=/home/app PYTHONDONTWRITEBYTECODE=1
USER app
# Module startup keeps /app on sys.path for imports made later by worker tasks.
CMD ["python", "-m", "celery", "-A", "worker.tasks:celery", "worker", "--loglevel=INFO", "--autoscale=8,1"]
