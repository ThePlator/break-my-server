#!/bin/bash
# Creates the shop's two logins. Passwords come from the environment, so none
# are stored in the image.
set -euo pipefail

: "${SHOP_APP_PASSWORD:?SHOP_APP_PASSWORD must be set}"
: "${SHOP_OPS_PASSWORD:?SHOP_OPS_PASSWORD must be set}"

# psql reads the passwords itself, which keeps them off its command line.
psql -v ON_ERROR_STOP=1 -U postgres -d shop <<'SQL'
\getenv app_password SHOP_APP_PASSWORD
\getenv ops_password SHOP_OPS_PASSWORD
CREATE ROLE shop_app LOGIN PASSWORD :'app_password';
CREATE ROLE shop_ops LOGIN PASSWORD :'ops_password';
SQL
