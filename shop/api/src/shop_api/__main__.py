import uvicorn

from shop_api.app import create_app
from shop_api.logs import configure_logging
from shop_api.settings import Settings

configure_logging()
uvicorn.run(
    create_app(Settings.from_env()),
    host="0.0.0.0",  # noqa: S104 - only reachable on the sandbox network
    port=8000,
    log_config=None,
    access_log=False,
    # Shorter than the gateway's 2 s stop limit, so blocked checkouts cannot hold up a restart.
    timeout_graceful_shutdown=1,
)
