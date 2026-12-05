# Memory hygiene

Weekly. Keeps your Store tidy; the principal decides the judgement calls.

1. Run `ea hygiene run --json`. It has already merged exact duplicates, flagged stale
   records (flagged, never deleted) and maintained the file. Do not undo any of that.
2. For each item in `review`, file one unthreaded choice and nothing else:
   `ea ask choice "<question>" --option "<option>" --option "<option>" --recommend <recommend>`
   (pass each `options` entry as its own `--option`, unchanged). Never close an overdue
   commitment yourself.
3. Run `ea task done <id> --gist "hygiene: <merged> merged, <flagged> flagged, <n> to review"`.

When the principal answers a choice, carry out the `ea` command named in the option they
picked; "leave it" options need nothing.
