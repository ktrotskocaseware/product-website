"""Container health check. Sends the public host name, because Django rejects
requests for hosts that are not listed in ALLOWED_HOSTS."""

import os
from urllib.request import Request, urlopen

host = os.environ["ALLOWED_HOSTS"].split(",")[0].strip()
urlopen(Request("http://127.0.0.1:8000/healthz/", headers={"Host": host}), timeout=3)  # nosec B310
