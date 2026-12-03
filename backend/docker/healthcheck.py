"""Container healthcheck: exit code 0 only when the API reports a healthy status.

Checks the application together with its database connection (GET /api/v1/health),
so the container is not reported healthy while PostgreSQL is unreachable.
"""

import http.client
import sys

HOST = "127.0.0.1"
PORT = 8000
PATH = "/api/v1/health"
TIMEOUT_SECONDS = 3.0


def main() -> int:
    connection = http.client.HTTPConnection(HOST, PORT, timeout=TIMEOUT_SECONDS)
    try:
        connection.request("GET", PATH)
        response = connection.getresponse()
        return 0 if response.status == 200 else 1
    except OSError:
        return 1
    finally:
        connection.close()


if __name__ == "__main__":
    sys.exit(main())
