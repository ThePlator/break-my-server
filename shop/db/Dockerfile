FROM postgres:16.16-bookworm@sha256:13549a9e842d6c688c77087e518976f54fa998fb961eeb642e9f86ff0af27caa

ENV POSTGRES_DB=shop

# Runs once, in name order, when the container starts with an empty data folder.
COPY init/ /docker-entrypoint-initdb.d/

# The setup phase does not listen on TCP and the seed loads releases last, so
# this passes only after the whole setup has finished.
# Often while starting, then seldom: every check starts a new program, which costs CPU.
HEALTHCHECK --interval=15s --timeout=3s --start-period=60s --start-interval=1s --retries=3 \
  CMD pg_isready -q -U postgres -h 127.0.0.1 && \
      test "$(psql -U postgres -d shop -Atc 'SELECT count(*) > 0 FROM releases')" = t
