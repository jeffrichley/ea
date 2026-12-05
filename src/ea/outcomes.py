"""How a script, a check or a delivery ended: each outcome word spelled once.

A script ends `ok`, `error` (it failed or would not start) or `timeout`. A check ends
`fire`, `quiet` or `error`. A delivery ends `delivered`, `quiet`, `none` or `error`.
"""

OK = "ok"
ERROR = "error"
TIMEOUT = "timeout"
FIRE = "fire"
QUIET = "quiet"
DELIVERED = "delivered"
NONE = "none"
