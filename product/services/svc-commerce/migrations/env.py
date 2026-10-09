from alembic import context
from wms_common.migrate import run_env

from wms_commerce.settings import Settings

run_env(context, Settings())
