"""Read-only connection supplied by the recipient, no local cluster bundled."""
import os
def dsn():
    return os.environ['PIPEGUARD_READER_DSN']
