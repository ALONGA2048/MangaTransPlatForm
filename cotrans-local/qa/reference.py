import json, pathlib, subprocess, re
root=pathlib.Path(__file__).parent
lines=subprocess.check_output(['docker','exec','manga-cotrans-local','sh','-c','grep -h "ClaudeTranslator.*=>" /app/result/log* | head -12']).decode().splitlines()
baseline=[json.loads(s) for s in (root/'baseline.jsonl').read_text(encoding='utf-8-sig').splitlines()]
records=[]
for row in baseline[:2]:
    out=[]
    for i,src in enumerate(row['src']):
        m=re.fullmatch(r'.*ClaudeTranslator\] (\d+): (.*) => (.+)',lines.pop(0))
        assert int(m[1])==i and src==m[2]
        out.append(m[3])
    records.append(dict(case=row['case'],src=row['src'],out=out))
(root/'reference.json').write_text(json.dumps(records,indent=2,ensure_ascii=False),encoding='utf8')
print('Verified exact source and order for',sum(len(r['out']) for r in records),'Claude log lines.')
