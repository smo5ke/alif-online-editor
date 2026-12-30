FROM debian:trixie-slim AS build
ARG ALIF_COMMIT=76c50acf5f2504a59e0c516f5c83e097033d1c4a
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git build-essential locales && rm -rf /var/lib/apt/lists/*
RUN git init /src && cd /src && git remote add origin https://github.com/alifcommunity/Alif.git \
    && git fetch --depth=1 origin "${ALIF_COMMIT}" && git checkout --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "${ALIF_COMMIT}" \
    && grep -Eq 'ALIF_VERSION[[:space:]]+"5\.4\.0"' source/AlifCore/Include/Main/AlifVersion.h
WORKDIR /src/linuxBuild
RUN sh configure && make -j2 freeze_release && make alif_release
RUN mkdir -p /jail/opt/alif && cp build/alif /jail/opt/alif/alif && cp -a ../library /jail/opt/alif/library \
    && ldd build/alif | awk '/=> \// {print $3} /^[[:space:]]*\// {print $1}' | sort -u | xargs -r -I '{}' cp -L --parents '{}' /jail \
    && mkdir -p /jail/usr/lib/locale && cp -a /usr/lib/locale/C.utf8 /jail/usr/lib/locale/ \
    && chmod -R a-w /jail \
    && /jail/opt/alif/alif -ن | grep -F '5.4.0' \
    && printf 'اطبع("ALIF_540_SMOKE")\n' > /tmp/smoke.alif \
    && /jail/opt/alif/alif /tmp/smoke.alif | grep -F ALIF_540_SMOKE
COPY sandbox.c /tmp/sandbox.c
RUN cc -Wall -Wextra -Werror -O2 /tmp/sandbox.c -o /alif-sandbox

FROM python:3.13-slim-trixie
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
# Reap orphaned interpreter children after a canceled run.
RUN apt-get update && apt-get install -y --no-install-recommends tini && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=build /jail /opt/jail-template
COPY --from=build /alif-sandbox /usr/local/bin/alif-sandbox
COPY server.py test_server.py integration_test.py ./
RUN python -m unittest -v test_server
EXPOSE 10000
ENTRYPOINT ["/usr/bin/tini", "-s", "--"]
CMD ["python", "server.py"]
