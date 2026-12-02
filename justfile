set shell := ["sh", "-cu"]

# The wayfinder map's takeable tickets, in map order. `--all` adds blocked and claimed ones.
frontier *args:
    @sh tools/frontier.sh {{args}}
