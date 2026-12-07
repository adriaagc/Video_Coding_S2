# syntax=docker/dockerfile:1

FROM mwader/static-ffmpeg:7.1 AS ffmpeg_bin

FROM alpine:3.21

# Create non-root user matching the API container (UID/GID 10001)
RUN addgroup -g 10001 -S appgroup && \
    adduser -u 10001 -S -G appgroup -H -s /sbin/nologin appuser && \
    mkdir -p /media && \
    chown -R 10001:10001 /media

# Copy the static FFmpeg and ffprobe binaries (includes libopenjpeg, no GUI/audio bloat)
COPY --from=ffmpeg_bin /ffmpeg /usr/local/bin/ffmpeg
COPY --from=ffmpeg_bin /ffprobe /usr/local/bin/ffprobe

WORKDIR /media

USER 10001:10001

ENTRYPOINT ["ffmpeg"]
CMD ["-version"]
