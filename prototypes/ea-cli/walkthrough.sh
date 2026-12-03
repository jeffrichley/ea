#!/bin/sh
# PROTOTYPE walkthrough: one realistic run through the verbs. Resets the demo state first.
# Run: sh prototypes/ea-cli/walkthrough.sh
cd "$(dirname "$0")"
rm -f PROTOTYPE_wipe_me.json
ea() { echo; echo "\$ ${EA_THREAD:+EA_THREAD=$EA_THREAD }EA_AGENT=${EA_AGENT:-pepper} ea $*"; uv run -q --with typer python ea_cli_prototype.py "$@"; echo "  (exit $?)"; }

echo "## 1. Session start: what the hook injects (L0)"
ea index
echo; echo "## 2. Recall, drilling down L1 -> L2 -> L3"
ea about Dana
ea show f1
ea find "accountant offce"
ea timeline e3
echo; echo "## 3. Writing: similar-item check, then supersede"
ea write fact --title "Dana's office moved to 40 Oak Ave" --about Dana --source email:9001
ea write fact --title "Dana's office moved to 40 Oak Ave" --about Dana --source email:9001 --supersedes f1
ea add person "Sam Ortiz" --gist "Roofer who quoted the 2026 roof repair" --source email:9002 --alias Sam
ea alias add e1 Sam
ea confirm c1 --source session:s52
echo; echo "## 4. Kinds: the duplicate guard"
ea kind create bills --description "Money owed" --field amount --field due --field payee
ea kind create subscription --description "Recurring service charge" --field amount --field renews --field vendor
echo; echo "## 5. Ledger: tasks, child tasks, depth cap, results"
ea task create "Ask Dana for her 1099 checklist" --to principal --brief "Need her list"
ea task create "Ask Dana for her 1099 checklist" --to principal --brief "Need her list" --due 2026-12-05
ea task create "Find brokerage 1099-B" --to pepper --parent t1 --brief "Schwab portal" 
ea task create "Download Schwab statement" --to pepper --parent t104 --brief "PDF"
ea task create "Log into Schwab" --to pepper --parent t105 --brief "creds"
ea task done t105 --gist "Statement saved to Drive/Taxes/2026/schwab-1099b.pdf" --ref document:d7
ea task list
echo; echo "## 6. Threads: read, mention, ask, handoff (as Pepper holding th1)"
export EA_THREAD=th1
ea whoami
ea mention marlow "Did we pay Lee & Co's 2025 invoice?"
ea post progress t1 "3 of 5 1099s found" --percent 60
ea ask approval --action email.send --target dana@leeco.example --as you --why "She asked for the 1099s by Dec 15" --gist "Send Dana the 3 1099s found so far" --payload @draft.json --scope "email.send to dana@leeco.example"
ea ask choice "File an extension?" --option "No::all docs by Mar 1" --option "Yes::Dana suggested it" --recommend 1 --gist "Extension for 2026 taxes?"
ea thread read th1
echo; echo "## 7. Marlow answers the mention (worker session, no thread)"
marlow() { (export EA_AGENT=marlow; unset EA_THREAD; ea "$@"); }
marlow post answer t106 "Yes, paid 2026-02-10, check #1142"
marlow about Dana --store pepper
marlow thread read th1
echo; echo "## 8. Forget is the principal's"
ea forget f1 --reason "wrong"
(export EA_PRINCIPAL=1; ea forget f1 --reason "old address, superseded anyway")
echo; echo "## 9. Hand the thread over"
ea post handoff marlow --reason "Now it's a money question" --gist "Taxes: 3/5 1099s in Drive, Dana emailed, extension pending"
ea thread read th1 --since i2
