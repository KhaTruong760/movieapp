from slowapi import Limiter
from slowapi.util import get_remote_address

# One shared limiter for the whole app. Routers import it to decorate the
# endpoints they want to protect, and main.py attaches it to the app.
#
# Requests are counted per client IP address. The counts live in this
# process's memory, so they reset when the server restarts and are not
# shared between several server processes. That is fine for a single
# instance; with more instances the counts would need to move to Redis.
limiter = Limiter(key_func=get_remote_address)

# Applied to /login and /register to slow down password guessing and
# mass account creation.
AUTH_RATE_LIMIT = "5/minute"
