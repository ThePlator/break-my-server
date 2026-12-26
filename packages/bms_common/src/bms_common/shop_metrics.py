"""The only questions the agent may ask Prometheus (LLD section 9)."""

from bms_common.ids import is_sandbox_id

# By route, because browsing is most of the traffic: over all routes together, a checkout that
# always fails would be about 2% of requests.
_QUERIES = {
    # In MiB, like the container's limit of 256.
    "api_memory_mb": "process_resident_memory_bytes{SBX} / 1048576",
    "api_error_rate": """
        (sum by (route) (rate(shop_http_requests_total{SBX, status=~"5.."}[1m]))
          or sum by (route) (rate(shop_http_requests_total{SBX}[1m])) * 0)
        / (sum by (route) (rate(shop_http_requests_total{SBX}[1m])) > 0)""",
    # An idle route gives NaN, and `>= 0` leaves it out.
    "api_p95_ms": """
        1000 * histogram_quantile(
          0.95, sum by (route, le) (rate(shop_http_request_seconds_bucket{SBX}[1m]))) >= 0""",
    "db_connections": "sum by (pool) (shop_db_connections_in_use{SBX})",
    "orders_per_min": "60 * sum(rate(shop_orders_total{SBX}[1m]))",
}
SHOP_METRICS = tuple(_QUERIES)


def shop_metric_query(name: str, sandbox_id: str) -> str:
    """The PromQL for one metric of one sandbox. The caller chooses nothing else."""
    if name not in _QUERIES:
        raise ValueError(f"unknown metric: {name!r}")
    if not is_sandbox_id(sandbox_id):
        raise ValueError(f"invalid sandbox ID: {sandbox_id!r}")
    query = _QUERIES[name].replace("{SBX", f'{{sandbox="{sandbox_id}"')
    return " ".join(query.split())
