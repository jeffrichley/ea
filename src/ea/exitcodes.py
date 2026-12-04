"""The exit codes `ea` agrees on, for every command an agent runs.

`ea start`, `stop` and `status` keep their own meanings for 3 and 4 (stopped, store
mismatch); they are the principal's, not an agent's.
"""

OK = 0
FAILED = 1
USAGE = 2
NEEDS_DECISION = 3
NOT_ALLOWED = 4
CAP_HIT = 5
