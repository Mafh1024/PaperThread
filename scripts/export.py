"""Export the PaperThread MySQL sample using the local mysql client."""
import json
import subprocess
import sys
from pathlib import Path

def rows(sql):
    command = ['mysql', *sys.argv[1:], '-BN', '--raw', '--default-character-set=utf8mb4', 'paperthread', '-e', sql]
    return map(json.loads, subprocess.check_output(command, text=True).splitlines())

papers = {}
for key, title, year in rows('SELECT JSON_ARRAY(id,name,year) FROM papers ORDER BY cited DESC,id'):
    papers[key] = dict(title=title or key, year=year, author=[], keyword=[], refs=[])

names = {}
for layer, table, column in [('author','authors','a'), ('keyword','keywords','k')]:
    for p, key, name in rows(f'SELECT JSON_ARRAY(p,id,name) FROM paper_{table} JOIN {table} ON id={column} ORDER BY p,id'):
        node = layer + ':' + key
        names[node] = name or key
        papers[p][layer].append(node)

# Only retain citations for which both papers are in this sample.
for p, target in rows('SELECT JSON_ARRAY(p,target) FROM citations JOIN papers ON target=id WHERE p<>target ORDER BY p,target'):
    papers[p]['refs'].append(target)

path = Path(__file__).resolve().parents[1] / 'public' / 'papers.json'
path.write_text(json.dumps(dict(papers=papers, names=names), ensure_ascii=False, separators=(',', ':')))
