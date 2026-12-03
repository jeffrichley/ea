#!/bin/bash
# usage: run.sh NAME SETTINGS.json PROMPT [extra claude args...]
D=/private/tmp/claude-501/-Users-jeffrichley-workspaces-ai-ea/fc17964c-fb23-4401-861d-f175476741f4/scratchpad/perm-exp
N=$1; S=$2; P=$3; shift 3
cd $D/home
claude -p "$P" --model ${MODEL:-haiku} --max-turns 25 --setting-sources "" --settings $D/settings/$S --output-format stream-json --verbose "$@" > $D/logs/$N.jsonl 2>$D/logs/$N.err
python3 - $D/logs/$N.jsonl <<'P'
import json,sys
for l in open(sys.argv[1]):
    try:e=json.loads(l)
    except:continue
    m=e.get('message',{})
    if e.get('type')=='assistant':
        for c in m.get('content',[]):
            if c['type']=='tool_use':print('CALL',c['name'],json.dumps(c['input'])[:300])
            elif c['type']=='text':print('SAY',c['text'][:600])
    elif e.get('type')=='user':
        for c in m.get('content',[]) if isinstance(m.get('content'),list) else []:
            if c.get('type')=='tool_result':
                t=c['content'] if isinstance(c['content'],str) else json.dumps(c['content'])
                print('  RESULT',('ERR ' if c.get('is_error') else ''),t[:300].replace('\n',' | '))
P
