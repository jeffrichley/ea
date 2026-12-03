#!/usr/bin/env python3
# PreToolUse guard: logs input, denies network commands and other-agent paths.
import json,sys,re
d=json.load(sys.stdin)
open('/private/tmp/claude-501/-Users-jeffrichley-workspaces-ai-ea/fc17964c-fb23-4401-861d-f175476741f4/scratchpad/perm-exp/logs/hook.log','a').write(json.dumps({k:d.get(k) for k in ('tool_name','tool_input','agent_id','agent_type','permission_mode','hook_event_name')})+'\n')
if d.get('tool_name')=='Agent': sys.exit(0)
ti=d.get('tool_input',{})
s=json.dumps(ti)
if re.search(r'\b(curl|wget|nc|ncat|urllib|fetch|socket|http\.client|requests)\b|https?://',s) or 'other-agent' in s:
    print("guard.py: blocked by hook",file=sys.stderr); sys.exit(2)
sys.exit(0)
